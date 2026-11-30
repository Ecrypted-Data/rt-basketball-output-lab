# 篮球检测 ROS 2 示范

本工作区复用仓库的 `samples/basketball.mp4` 和颜色分割检测。示范在 Ubuntu 24.04、ROS 2 Jazzy 下运行。原仓库的离线示例仍在仓库根目录。构建前退出 Python 虚拟环境。

```bash
sudo apt install ros-jazzy-ros-base ros-jazzy-vision-msgs ros-jazzy-cv-bridge \
  ros-jazzy-rqt-graph ros-jazzy-rqt-image-view ros-jazzy-rosbag2-storage-mcap \
  ros-jazzy-std-srvs ros-jazzy-rosidl-default-generators \
  python3-colcon-common-extensions python3-opencv
cd ros2_ws
source /opt/ros/jazzy/setup.bash
colcon build --symlink-install
source install/setup.bash
```

后续命令均在 `ros2_ws` 下运行。每个新终端都先执行 `source install/setup.bash`。构建与运行使用 ROS 安装时配套的系统 Python。

## 节点、话题和参数

```bash
# 只演示节点启动与独立重启，不发布图像
ros2 run ball_vision video_source --ros-args -p video:="$PWD/../samples/basketball.mp4" -p publish_images:=false
ros2 node list
ros2 node info /video_source

# 停掉独立节点后，启动整条链路
ros2 launch ball_vision ball_pipeline.launch.py video:="$PWD/../samples/basketball.mp4"
ros2 run rqt_graph rqt_graph
ros2 run rqt_image_view rqt_image_view /ball/debug_image
ros2 topic echo /ball/detection --once
ros2 param set /detector minimum_fill 0.7

# 看预览端的过期、中断和恢复，并在暂停时重置计数
ros2 param set /video_source paused true
ros2 service call /preview/reset_stats std_srvs/srv/Trigger '{}'
ros2 param set /video_source paused false
```

`/camera/image_raw` 和 `/ball/debug_image` 使用 Best Effort。自带的预览节点在终端输出状态和计数，rqt 图像里显示检测节点画出的标记。预览节点和可视化窗口各自订阅不同的话题。

## 录包、回放和片段复查

```bash
bash scripts/record.sh original_bag
ros2 bag info original_bag
```

停止录包和实时链路，再分别在三个终端运行以下三条命令。等录包器发现 `/ball/detection` 后开始播放，播放完毕后用 Ctrl+C 停止录包。

```bash
ros2 launch ball_vision ball_pipeline.launch.py use_video_source:=false
ros2 bag record -s mcap -o replay_results /ball/detection
ros2 bag play original_bag --topics /camera/image_raw --rate 0.5
```

可按原始图像的时间戳比较同一帧两次的检测结果。单独开一个进程启动动作服务端，再从另一个终端发送请求。

```bash
python3 scripts/compare_replay.py original_bag replay_results
ros2 run ball_vision review
ros2 run ball_vision review_client "$PWD/original_bag" --frame-count 60
ros2 run ball_vision review_client "$PWD/original_bag" --frame-count 200 --cancel-after 0.5
```

复查动作沿用仓库默认检测阈值，`--start-frame` 从录包里的第 0 帧开始计数。复查用于演示动作的进度、结果和取消。

## 对照队列位置

关闭其他示范节点后运行。每组会录制自己的 MCAP 文件，在输出目录预留约 600 MB。

```bash
python3 scripts/benchmark.py ../samples/basketball.mp4 evidence/run
cat evidence/run/summary.csv
```

四组均以 30 FPS 定时读取同一视频，并将检测处理时间补到至少 50 ms（实际处理超过 50 ms 时不额外等待）。前两组在订阅回调内直接处理，分别使用深度 10 和 1。后两组的订阅深度都为 1，分别以最多 10 帧按序处理（缓存满时淘汰最早一帧）和只留最新一帧的方式在节点内部等待。结果年龄从发布图像时的时间戳算到 preview 收到检测消息；缺录数由图像时间戳逐帧比较得到。
