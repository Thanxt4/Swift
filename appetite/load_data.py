
from roboflow import Roboflow
rf = Roboflow(api_key="2NVZjFHZkC9qJkmH1uX9")
project = rf.workspace("s-workspace-ck6ee").project("mf1_sweet-potato")
version = project.version(2)
dataset = version.download("yolov11")

                