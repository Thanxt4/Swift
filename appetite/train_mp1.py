from ultralytics import YOLO

# Dataset: Roboflow "mp1-finished" v2 (4 classes)
#   0 = Brown Rice
#   1 = French Bean
#   2 = Punpkin        (typo in data.yaml, can be renamed to "Pumpkin")
#   3 = Purple Potato

# Path to the data.yaml that came with the Roboflow download.
# Change this to where the dataset folder is on your PC.
DATA_YAML = r"C:\Users\49553\Desktop\AI Rawmat\appetite\MP1-finished-2\data.yaml"

# Which classes to train on:
#   None          -> train all 4 classes in one model (recommended)
#   [0]           -> train only Brown Rice
#   [0, 2]        -> train only Brown Rice + Punpkin
CLASSES = None

# Name of the run folder in runs/segment/
RUN_NAME = "my_food_model_MP1"


def main():
    # Segmentation model, same as the other food models.
    # If your Roboflow labels are boxes only (no polygons), use "yolo11s.pt"
    # and remove copy_paste / overlap_mask below.
    model = YOLO("yolo11s-seg.pt")

    model.train(
        data=DATA_YAML,
        classes=CLASSES,

        imgsz=640,
        epochs=120,
        batch=8,
        workers=2,
        device=0,
        patience=30,
        name=RUN_NAME,

        # Color: keep hue small so the classes keep their real colors
        # (brown rice vs purple potato vs pumpkin are mostly told apart by color)
        hsv_h=0.01,
        hsv_s=0.2,
        hsv_v=0.4,

        # Geometry: top-down view, so any rotation is fine
        degrees=180,
        scale=0.3,
        fliplr=0.5,
        flipud=0.3,
        translate=0.1,

        mosaic=1.0,
        copy_paste=0.5,
        mixup=0.0,
        close_mosaic=15,
        overlap_mask=True,

        optimizer="AdamW",
        lr0=0.001,
        lrf=0.01,
        warmup_epochs=5,
        weight_decay=0.0005,
    )

    # Check the best weights on the test split (per-class mAP is printed).
    # trainer.best is the real path, even if YOLO renamed the run to e.g. my_food_model_MP12
    best = YOLO(model.trainer.best)
    best.val(data=DATA_YAML, split="test", classes=CLASSES)

    # Export to ONNX for the deploy server
    best.export(format="onnx")


if __name__ == "__main__":
    main()
