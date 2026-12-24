# New Flow, UX/UI

## 1. เพิ่ม Screen Library

แยกภาพหน้าจอต้นฉบับ (Screen) ออกจากภาพที่ครอบไว้ (Template)

เมื่อ Capture หน้าจอครั้งแรกแล้ว ให้สามารถนำกลับมาใช้กับ Flow อื่นได้ทันที ไม่ต้อง Capture หรือ Crop ใหม่ทุกครั้ง

- Screen: ภาพหน้าจอทั้งหมด
- Template: ส่วนที่เลือกจาก Screen
- Step: Action ที่ใช้งาน Screen หรือ Template
- Flow: ลำดับของ Steps

## 2. รองรับ Resolution ที่เปลี่ยนไป

ถ้าเปลี่ยนเฉพาะขนาดหน้าต่าง BlueStacks แต่ Android Resolution ภายในยังเท่าเดิม **ไม่จำเป็นต้องปรับอะไร** เพราะ ADB จับภาพจาก Android โดยตรง

แต่หากเปลี่ยน Android Resolution จริง แนะนำให้เก็บพิกัดแบบ **Normalized Coordinates**

ส่วน Template ให้เก็บภาพต้นฉบับและ Reference Resolution ไว้ แล้ว Scale Template ตาม Resolution ของ Device ตอนตรวจจับ

ไม่ควร Resize ทับภาพต้นฉบับที่บันทึกไว้ และหาก Aspect Ratio หรือ UI Scaling เปลี่ยน ควรตรวจสอบความแม่นยำใหม่

## 3. ลดความซับซ้อนของ Navigation

ปัจจุบัน Flow Builder, Workflows, Teach Mode และ Templates มีหน้าที่ทับซ้อนกันค่อนข้างเยอะ

ผมแนะนำให้ปรับเหลือ 6 เมนู

| Menu         | หน้าที่                           |
| ------------ | --------------------------------- |
| Dashboard    | เลือกและรัน Flow                  |
| Flow Builder | สร้าง แก้ไข และทดสอบ Flow ทั้งหมด |
| Library      | จัดการ Screens และ Templates      |
| Devices      | จัดการ ADB Connection             |
| Logs         | ประวัติและ Diagnostic             |
| Settings     | ตั้งค่าระบบ                       |

ย้าย Workflows และ Teach Mode เข้าไปเป็น Feature ภายใน Flow Builder

## 4. ปรับ Flow Builder

แนวคิดสำคัญคือผู้ใช้สามารถสร้าง Flow ได้ครบจากหน้าเดียว โดยไม่ต้องสลับไปมาหลายเมนู ตัวอย่างนี้เป็น UI Prototype ยังไม่เชื่อมต่อ ADB จริง

## 5. Simplify Step Types

ใช้ชื่อ Action ที่เข้าใจง่ายขึ้น และซ่อนค่าทางเทคนิคไว้ใน Advanced Settings

| Action         | หน้าที่                     |
| -------------- | --------------------------- |
| Find & Tap     | ค้นหารูปแล้วกด              |
| Tap Position   | กดตำแหน่งที่กำหนด           |
| Wait for Image | รอจนพบรูป                   |
| Wait           | รอตามเวลา                   |
| Condition      | ตรวจสอบเงื่อนไข Then / Else |
| Repeat         | ทำซ้ำ                       |
| Run Flow       | เรียก Flow อื่น             |

ค่า Threshold, ROI, Timeout, Expected Screen และ Retry Limit ให้ใช้ค่า Default ก่อน ผู้ใช้ค่อยเปิด Advanced เมื่อจำเป็น

## 6. เพิ่ม Quick Teach Mode

นี่คือ Feature ที่แนะนำมากที่สุดสำหรับระบบ

1. Capture หน้าจอ หรือเลือกจาก Screen Library
2. ลากเลือกปุ่ม
3. เลือก Action
4. กด Add Step
5. ทำซ้ำจนจบ Flow
   หากพบ Template ที่เคยบันทึกไว้แล้ว ให้แนะนำให้นำของเดิมกลับมาใช้แทนการสร้างซ้ำ

**สรุป:** ไม่จำเป็นต้องรื้อ Automation Engine ที่ทำไว้แล้วครับ ให้เน้นปรับ UX และระบบจัดเก็บภาพก่อน เป้าหมายคือ **Capture Once, Reuse Anywhere** และทำให้การสร้าง Flow ใหม่สามารถทำได้จากหน้าเดียวโดยใช้ภาพที่มีอยู่แล้ว

ส่วน Resolution Scaling ต้องทดสอบกับ BlueStacks จริง โดยเฉพาะกรณีที่ Aspect Ratio และ DPI เปลี่ยนไปด้วยครับ
