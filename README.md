# Swift QC

เปิด PowerShell ที่โฟลเดอร์โปรเจกต์ แล้วติดตั้ง dependencies ครั้งแรก ถ้ามี `.venv` อยู่แล้ว ให้ข้ามคำสั่งสร้าง venv

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\deploy\requirements.txt
```

เปิด `run-local.cmd` แล้วเข้า [หน้า Login](http://127.0.0.1:8080/login) ระบบโหลดโมเดล Finished Product ทั้ง 7 จาก `model/<รหัส>_best.pt` ในโปรเจกต์อัตโนมัติ ถ้าไฟล์ของชุดใดไม่มี ระบบค้นชื่อเดียวกันใน `Downloads/Model` และเปิดหน้าต่าง Browse หากยังหาไฟล์ได้ไม่ครบ

เปิดเซิร์ฟเวอร์โดยตรงได้ด้วยคำสั่งนี้

```powershell
.\.venv\Scripts\python.exe -B -X utf8 .\deploy\main.py
```

ใช้บัญชี QC ที่มีอยู่ในฐานข้อมูล หรือสร้างบัญชีสำหรับเครื่องนี้ด้วยคำสั่งนี้ ระบบจะถามรหัสผ่าน

```powershell
.\.venv\Scripts\python.exe .\deploy\manage_users.py add my-qc --role intermediate
```

ข้อมูลและรูปผลตรวจอยู่ใน `data` ตั้ง `QC_DATA_DIR` ได้ถ้าต้องการใช้โฟลเดอร์ข้อมูลอื่น หยุดเซิร์ฟเวอร์ด้วย Ctrl+C ก่อนเปลี่ยนไฟล์โมเดล แล้วเปิดเซิร์ฟเวอร์ใหม่

## กล้องและประวัติ Finished Product

เลือกชุดโมเดล จากนั้นเลือก **Camera** แล้วกด **OPEN CAMERA** เพื่อเปิดหน้าต่าง **Camera Capture + ROI** บน Windows เครื่องที่ต่อกล้อง ระบบใช้ DirectShow ช่อง `0` ให้ปรับกรอบ ROI และตั้งค่ากล้องหรือโหลด/บันทึกโปรไฟล์ในหน้าต่างเดียวกัน แล้วกด **CAPTURE & ANALYZE**

ใช้ **SAVE RESULT** และขั้นตอนอนุมัติเพื่อบันทึกผล ประวัติและภาพของ Finished อยู่ใน `data/finished`
