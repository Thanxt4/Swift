# Swift QC

เปิด PowerShell ที่โฟลเดอร์โปรเจกต์ แล้วติดตั้ง dependencies ครั้งแรก ถ้ามี `.venv` อยู่แล้ว ให้ข้ามคำสั่งสร้าง venv

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\deploy\requirements.txt
```

เปิด `run-local.cmd` แล้วกด **Browse…** เพื่อเลือกไฟล์ YOLO `.pt` หรือ `.onnx` หนึ่งไฟล์ต่อรหัสผลิตภัณฑ์ใน Finished Product ใช้โมเดลที่มีคลาสครบตามชุดสินค้า รวมถึง MP1 กด **บันทึกและเปิดเซิร์ฟเวอร์** แล้วเข้า [หน้า Login](http://127.0.0.1:8080/login) โปรแกรมจำพาธที่เลือกไว้ใน `data/models.json`

ถ้าจะเปิดเซิร์ฟเวอร์ด้วยไฟล์ที่เลือกไว้แล้ว

```powershell
.\.venv\Scripts\python.exe -B -X utf8 .\deploy\main.py
```

ใช้บัญชี QC ที่มีอยู่ในฐานข้อมูล หรือสร้างบัญชีสำหรับเครื่องนี้ด้วยคำสั่งนี้ ระบบจะถามรหัสผ่าน

```powershell
.\.venv\Scripts\python.exe .\deploy\manage_users.py add my-qc --role intermediate
```

ข้อมูลและรูปผลตรวจอยู่ใน `data` ตั้ง `QC_DATA_DIR` ได้ถ้าต้องการใช้โฟลเดอร์ข้อมูลอื่น หยุดเซิร์ฟเวอร์ด้วย Ctrl+C ก่อนเปิด `run-local.cmd` เพื่อเปลี่ยนโมเดล

## กล้องและประวัติ Finished Product

เลือกชุดโมเดล จากนั้นเลือก **Camera** แล้วกด **OPEN CAMERA** เพื่อเปิดหน้าต่าง **Camera Capture + ROI** บน Windows เครื่องที่ต่อกล้อง ระบบใช้ DirectShow ช่อง `0` ให้ปรับกรอบ ROI และตั้งค่ากล้องหรือโหลด/บันทึกโปรไฟล์ในหน้าต่างเดียวกัน แล้วกด **CAPTURE & ANALYZE**

ใช้ **SAVE RESULT** และขั้นตอนอนุมัติเพื่อบันทึกผล ประวัติและภาพของ Finished อยู่ใน `data/finished`
