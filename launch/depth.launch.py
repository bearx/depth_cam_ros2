from ament_index_python.packages import get_package_share_path
from launch import LaunchDescription
from launch.actions import DeclareLaunchArgument
from launch.substitutions import LaunchConfiguration
from launch_ros.actions import Node


def generate_launch_description():
    default = str(get_package_share_path("depth_cam") / "config" / "depth.yaml")
    return LaunchDescription(
        [
            DeclareLaunchArgument("config", default_value=default),
            Node(
                package="depth_cam",
                executable="depth_node",
                output="screen",
                parameters=[LaunchConfiguration("config")],
            ),
        ]
    )
