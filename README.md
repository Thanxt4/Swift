# Swift QC

## เปิดโปรเจกต์บน Windows

เปิด PowerShell ที่โฟลเดอร์โปรเจกต์ แล้วติดตั้ง dependencies ครั้งแรก ถ้ามี `.venv` อยู่แล้ว ให้ข้ามคำสั่งสร้าง venv

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r .\deploy\requirements.txt
```

เปิด PowerShell แล้วรันคำสั่งต่อไปนี้ เมื่อเซิร์ฟเวอร์พร้อม ให้เปิด [หน้าเข้าสู่ระบบ](http://127.0.0.1:8080/login)

```powershell
cd 'C:\Users\wikra\Desktop\Swift'
.\run-local.cmd
```

เปิดเซิร์ฟเวอร์โดยตรงได้ด้วยคำสั่งนี้

```powershell
.\.venv\Scripts\python.exe -B -X utf8 .\deploy\main.py
```

## Intermediate Product

เปิด [หน้า Intermediate Product](http://127.0.0.1:8080/intermediate) แล้วเข้าสู่ระบบด้วยบัญชี `intermediate-product` หรือบัญชีที่มีสิทธิ์ Intermediate หากเข้าสู่ระบบด้วยบัญชี Finished ให้กดออกจากระบบก่อนสลับบัญชี

ถ้าจำรหัสผ่านไม่ได้ ให้เปิด PowerShell อีกหน้าต่างที่โฟลเดอร์โปรเจกต์ แล้วสร้างบัญชี `my-qc` สำหรับเครื่องนี้ ระบบจะให้ตั้งรหัสผ่าน จากนั้นเข้าสู่ระบบด้วย `my-qc`

```powershell
.\.venv\Scripts\python.exe .\deploy\manage_users.py add my-qc --role intermediate
```

ข้อมูลและรูปผลตรวจอยู่ใน `data` ตั้ง `QC_DATA_DIR` ได้ถ้าต้องการใช้โฟลเดอร์ข้อมูลอื่น หยุดเซิร์ฟเวอร์ด้วย Ctrl+C ก่อนเปลี่ยนไฟล์โมเดล แล้วเปิดเซิร์ฟเวอร์ใหม่

เลือก **Camera** แล้วกด **OPEN CAMERA** หากเบราว์เซอร์ขอสิทธิ์ ให้กดอนุญาตใช้กล้อง ปรับขนาด ROI แล้วกด **CAPTURE & ANALYZE**

หลังวิเคราะห์ภาพ ให้กด **Labels ON/OFF** ข้าง **BBOX** เพื่อเปิดปิดชื่อคลาสและค่า confidence กรอบตรวจจับและจำนวนชิ้นยังแสดงตามผลวิเคราะห์เดิม ถ้า Intermediate เรียก API จากเซิร์ฟเวอร์แยก ให้ใช้ backend เวอร์ชันล่าสุดบนเซิร์ฟเวอร์นั้นด้วย

## Finished Product

เปิด [หน้า Finished Product](http://127.0.0.1:8080/finished) แล้วเข้าสู่ระบบด้วยบัญชี `finished-product` หรือบัญชีที่มีสิทธิ์ Finished หากเข้าสู่ระบบด้วยบัญชี Intermediate ให้กดออกจากระบบก่อนสลับบัญชี

ถ้าจำรหัสผ่านไม่ได้ ให้เปิด PowerShell อีกหน้าต่างที่โฟลเดอร์โปรเจกต์ แล้วสร้างบัญชี `my-finished` สำหรับเครื่องนี้ ระบบจะให้ตั้งรหัสผ่าน จากนั้นเข้าสู่ระบบด้วย `my-finished`

```powershell
.\.venv\Scripts\python.exe .\deploy\manage_users.py add my-finished --role finished
```

เมื่อเปิดด้วย `run-local.cmd` ระบบจะหาโมเดล Finished ทั้ง 7 จาก `model/<รหัส>_best.pt` ก่อน จากนั้นค้นชื่อเดียวกันใน `Downloads/Model` และเปิดหน้าต่าง Browse หากยังหาไฟล์ได้ไม่ครบ

เลือกชุดโมเดล จากนั้นเลือก **Camera** แล้วกด **OPEN CAMERA** เพื่อเปิดหน้าต่าง **Camera Capture + ROI** บน Windows เครื่องที่ต่อกล้อง ระบบใช้ DirectShow ช่อง `0` ให้ปรับกรอบ ROI และตั้งค่ากล้องหรือโหลด/บันทึกโปรไฟล์ในหน้าต่างเดียวกัน แล้วกด **CAPTURE & ANALYZE**

หลังวิเคราะห์ภาพ ให้กด **Labels ON/OFF** ข้าง **BBOX** เพื่อเปิดปิดชื่อคลาสและค่า confidence โดยกรอบตรวจจับยังแสดงอยู่

ใช้ **SAVE RESULT** และขั้นตอนอนุมัติเพื่อบันทึกผล ประวัติและภาพของ Finished อยู่ใน `data/finished`
