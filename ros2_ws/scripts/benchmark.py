"""Measure identical ROS 2 inputs under four queue configurations."""
import argparse
import csv
import math
import os
import signal
import subprocess
import time
from contextlib import contextmanager
from pathlib import Path

import rosbag2_py
from rclpy.serialization import deserialize_message
from sensor_msgs.msg import Image

CASES = [
    ("inline-depth10", 10, "inline"),
    ("inline-depth1", 1, "inline"),
    ("fifo-depth1", 1, "fifo"),
    ("latest-depth1", 1, "latest"),
]
COLUMNS = [
    "case", "published", "processed", "received", "over_100ms", "over_100_pct",
    "age_p95_ms", "app_wait_p95_ms", "raw_recorded", "raw_missing",
]


@contextmanager
def run_logged(command, path):
    with path.open("w") as output:
        process = subprocess.Popen(
            command, stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
        )
        try:
            yield process
        finally:
            if process.poll() is None:
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    os.killpg(process.pid, signal.SIGKILL)
                    process.wait()


def wait_for(text, path, process, timeout=30):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if text in path.read_text(errors="replace"):
            return
        if process.poll() is not None:
            break
        time.sleep(0.2)
    raise RuntimeError(f"Expected {text!r} in {path}")


def rows(path):
    with path.open() as source:
        return list(csv.DictReader(source))


def saved_raw_stamps(bag):
    reader = rosbag2_py.SequentialReader()
    reader.open(rosbag2_py.StorageOptions(uri=str(bag), storage_id="mcap"),
                rosbag2_py.ConverterOptions("", ""))
    reader.set_filter(rosbag2_py.StorageFilter(topics=["/camera/image_raw"]))
    stamps = set()
    while reader.has_next():
        _, data, _ = reader.read_next()
        stamp = deserialize_message(data, Image).header.stamp
        stamps.add(stamp.sec * 1_000_000_000 + stamp.nanosec)
    return stamps


def p95(values):
    ordered = sorted(values)
    return round(ordered[math.ceil(0.95 * len(ordered)) - 1], 2)


def summarize(directory):
    source = {int(row["stamp_ns"]) for row in rows(directory / "source.csv")}
    detector = rows(directory / "detector.csv")
    preview = rows(directory / "preview.csv")
    ages = [float(row["age_ms"]) for row in preview]
    waits = [
        (int(row["start_ns"]) - int(row["enqueue_ns"])) / 1e6
        for row in detector if row["enqueue_ns"]
    ]
    saved = saved_raw_stamps(directory / "bag")
    stale = sum(age > 100 for age in ages)
    return {
        "case": directory.name, "published": len(source), "processed": len(detector),
        "received": len(preview), "over_100ms": stale,
        "over_100_pct": round(100 * stale / len(ages), 2), "age_p95_ms": p95(ages),
        "app_wait_p95_ms": p95(waits) if waits else "",
        "raw_recorded": len(source & saved), "raw_missing": len(source - saved),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("video", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    video, destination = args.video.resolve(strict=True), args.output.resolve()
    destination.mkdir(parents=True, exist_ok=False)
    with (destination / "summary.csv").open("w", newline="") as summary:
        writer = csv.DictWriter(summary, fieldnames=COLUMNS)
        writer.writeheader()
        for name, depth, policy in CASES:
            directory = destination / name
            directory.mkdir()
            launch_log = directory / "launch.log"
            record_log = directory / "record.log"
            with run_logged([
                "ros2", "launch", "ball_vision", "ball_pipeline.launch.py",
                f"video:={video}", "paused:=true", "loop:=false", "fps:=30.0",
                "simulated_delay_ms:=50", f"trace_dir:={directory}",
                f"subscription_depth:={depth}", f"pending_policy:={policy}",
            ], launch_log) as launch:
                wait_for("Source started", launch_log, launch)
                wait_for("STATS", launch_log, launch)
                with run_logged([
                    "ros2", "bag", "record", "-s", "mcap", "-o", str(directory / "bag"),
                    "/camera/image_raw", "/ball/detection",
                ], record_log) as record:
                    wait_for("Subscribed to topic '/camera/image_raw'", record_log, record)
                    wait_for("Subscribed to topic '/ball/detection'", record_log, record)
                    subprocess.run(["ros2", "param", "set", "/video_source", "paused", "false"],
                                   check=True, timeout=12)
                    wait_for("END_OF_INPUT", launch_log, launch)
                    time.sleep(1.2)
            result = summarize(directory)
            writer.writerow(result)
            summary.flush()
            print(result, flush=True)


if __name__ == "__main__":
    main()
