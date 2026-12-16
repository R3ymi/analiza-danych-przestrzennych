from ultralytics import YOLO

model = YOLO("yolo11n-obb.pt")

print(model.names) #all classes {0: 'plane', 1:'ship', ...}

result = model.predict("opole_25cm.tif", imgsz=1024)[0]
print(len(result.obb)) # number of detected objects
print(result.obb.xyxyxyxy[0]) # 4 corners (x,y) of the first box, in pixels
print([result.names[int(c)] for c in result.obb.cls[:5]]) #classes of the first five
