from pathlib import Path

from setuptools import Extension, setup

documentation_dirs = (
    Path("docs/comparison"),
    Path("docs/comparison/kitti-native"),
    Path("docs/comparison/astra"),
    Path("docs/comparison/pipeline"),
    Path("docs/comparison/cpu"),
    Path("scripts"),
)

setup(
    name="depth_cam",
    version="0.1.0",
    packages=["depth_cam"],
    ext_modules=[
        Extension("depth_cam._png", ["depth_cam/_png.c"], libraries=["deflate"], optional=True)
    ],
    data_files=[
        ("share/ament_index/resource_index/packages", ["resource/depth_cam"]),
        ("share/depth_cam", ["package.xml", "README.md", "README.zh-CN.md", "LICENSE", "LICENSE-APACHE-2.0"]),
        ("share/depth_cam/launch", ["launch/depth.launch.py"]),
        (
            "share/depth_cam/config",
            [str(p) for p in sorted(Path("config").glob("*")) if p.is_file()],
        ),
        *[
            (
                f"share/depth_cam/{directory}",
                [str(p) for p in sorted(directory.iterdir()) if p.is_file()],
            )
            for directory in documentation_dirs
            if directory.exists()
        ],
    ],
    install_requires=["setuptools"],
    extras_require={"test": ["pytest"]},
    entry_points={
        "console_scripts": [
            "depth_node = depth_cam.node:main",
            "download = depth_cam.download:main",
            "prepare_metric = depth_cam.prepare:main",
            "benchmark = depth_cam.benchmark:main",
            "evaluate = depth_cam.evaluate:main",
        ]
    },
)
