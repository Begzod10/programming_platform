"""Which course each of the 100 printed test questions comes from. Read-only."""
import asyncio, json, re, sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select

from app.db import base as _base  # noqa: F401
from app.db.database import AsyncSessionLocal
from app.models.course import Course
from app.models.lesson import Lesson, LessonVocabulary
from app.models.lesson_question import LessonQuestion

QUESTIONS = json.loads(r'''[
"Qaysi CSS uslubi eng yuqori ustuvorlikka ega?",
"pattern atributi nima uchun ishlatiladi?",
"Matnni gorizontal markazga tekislaydigan xususiyat qaysi?",
"CSS xossasi bo'lib, psevdo-elementlarda ko'rsatiladigan kontentni belgilaydi.",
"Animatsiyaning tezlanish usulini belgilovchi CSS xossasi (ease, linear va boshqalar).",
"CSS transition va animation ning farqi nima?",
"CSS xossasi, kataklar orasidagi chiziqlarni birlashtirib, yagona chiziq hosil qiladi.",
"Elementning ichki masofasini (kontent va chegara orasini) qaysi xususiyat belgilaydi?",
"backdrop-filter ichida ishlatiladigan funksiya bo'lib, orqa fondagi kontentni xiralashtiradi.",
"Saytning skeleti, matn va elementlarning joylashishini belgilovchi til.",
"HTML elementi bo'lib, forma konteyneri vazifasini bajaradi va action, method atributlariga ega bo'lishi mumkin.",
"HTML nima?",
"Ikkita positioned element z-index belgilanmasdan ustma-ust kelsa, qaysi biri tepada ko'rinadi?",
"Grid konteynerdagi ustunlar soni va kengligini belgilovchi CSS xususiyati.",
"type=\"email\" bilan brauzerda avtomatik validatsiya ishlaydimi?",
"Elementning balandligini belgilovchi CSS xossasi.",
"Raqamlar uchun minimal va maksimal qiymatlarni belgilovchi atributlar.",
"Element atrofida chiziq (ramka) chizish uchun CSS xossasi.",
"CSS yordamida elementlarga harakat va jonlilik berish usuli.",
"cubic-bezier() funksiyasi nima uchun ishlatiladi?",
"Kartochkaga soya (shadow) berish uchun CSS xususiyati?",
"Oddiy matnlarni yozish uchun ishlatiladigan paragraf tegi.",
"CSS xossasi, element ichidagi ortiqcha kontentni qanday ko'rsatishni belgilaydi.",
"var(--color, red) da red nimani bildiradi?",
"Div ichiga div qo'ysa bo'ladimi?",
"Ro'yxat belgisini (marker) olib tashlash uchun CSS xususiyati?",
"<div> tegi qanday elementga kiradi?",
"CSS da ID selektori qanday belgi bilan boshlanadi?",
"Class va ID ning farqi nima?",
"Elementning tashqi masofasini (boshqa elementlargacha) qaysi xususiyat belgilaydi?",
"Modal oyna (dialog) ni ekran markaziga joylashtirish uchun odatiy usul?",
"justify-content xususiyati nimani boshqaradi?",
"Matn uchun shrift turini belgilovchi CSS xossasi.",
"Elementning o'ng tomonidan masofani belgilash uchun ishlatiladigan CSS xossasi.",
"CSS media query ga o'xshash, lekin konteynerning o'z o'lchamiga qarab stil berish usuli.",
"Matnni keyingi qatorga o'tkazadigan teg qaysi?",
"Elementni flex konteynerga aylantirib, Flexbox ni yoqish uchun ishlatiladi.",
"background-attachment: fixed ba'zi mobil brauzerlarda qanday muammoga duch kelishi mumkin?",
"Scroll qilganda ma'lum nuqtaga yetganda \"yopishib qoladigan\" position qiymati?",
"CSS qoidalari HTML hujjatining <style> tegi ichida, <head> qismida yoziladi.",
"Jadval sarlavha katakchasini yaratish uchun qaysi teg?",
"min-width va max-width media query larning farqi nima?",
"Juft va toq qatorlarni turlicha ranglash uchun CSS pseudo-klass?",
"Elementning pastki qismidan masofani belgilash uchun ishlatiladigan CSS xossasi.",
"CSS da class selektori qanday belgi bilan boshlanadi?",
"HTML elementi, sahifadagi bo'sh xona yoki umumiy konteyner sifatida ishlatiladi, dizayn uchun mos.",
"Tepadagi doimiy ko'rinadigan menyu elementi, odatda fixed position bilan yaratiladi.",
"Sarlavha teglari qancha darajadan iborat?",
"position: fixed element nimaga nisbatan joylashadi?",
"Dizayn va kod yozishda avval kichik ekranlar uchun ishlash yondashuvi.",
"Div elementiga chegara qo'shish uchun qaysi CSS xususiyati?",
"z-index xususiyati sticky navbar uchun nima uchun kerak bo'lishi mumkin?",
"Sticky elementning qaysi nuqtada \"yopishishini\" belgilash uchun qaysi xususiyat kerak?",
"Forma ma'lumotlarini yuborish uchun tugma turi?",
"Rasm yuklanmasa, uning o'rniga ko'rinadigan matn qaysi atributda yoziladi?",
"Matnning rangini belgilash uchun CSS xossasi.",
"CSS o‘zgaruvchilari, qiymatlarni qayta ishlatish uchun maxsus belgilangan o‘zgaruvchilar.",
"Flex-container ichidagi individual bolalar elementlar.",
"Flex elementlarning ko‘p qatorga o‘ralishini boshqaruvchi xususiyat.",
"Bitta elementga bir nechta animatsiyani bir vaqtda qo'llash mumkinmi?",
"Matnga soyani qo‘shish uchun ishlatiladigan CSS xossasi.",
"Elementlarning sahifada odatdagi tartibda joylashish holati.",
"CSS da izoh qanday yoziladi?",
"Brauzerlar uchun maxsus CSS prefikslari (-webkit-, -moz- kabi) to‘plami.",
"Grid elementlari orasidagi bo‘shliqni belgilovchi xususiyat, margin bilan solishtirganda toza bo‘shliq hosil qiladi.",
"Jadval satrini yaratish uchun qaysi teg?",
"Mobil qurilmada sahifa to'g'ri masshtabda ko'rinishi uchun qaysi teg kerak?",
"Global CSS o'zgaruvchilari qayerda e'lon qilinadi?",
"Jadval yaratish uchun asosiy HTML tegi qaysi?",
"Ternumli (raqamli) ro'yxat uchun qaysi teg ishlatiladi?",
"background-attachment: fixed berilganda fon rasm scroll paytida qanday tutadi?",
"box-sizing: border-box nima qiladi?",
"Sichqoncha element ustiga kelganda ishlaydigan psevdo-klass qaysi?",
"Animatsiya qancha vaqt davom etishini belgilaydigan xususiyat?",
"CSS nima vazifani bajaradi?",
"Bir sahifada bir ID necha marta ishlatilishi mumkin?",
"Ota-elementga beriladigan xususiyat bo‘lib, uni grid konteynerga aylantiradi va uning bolalari grid item bo‘ladi.",
"Hamburger menyu nima uchun ishlatiladi?",
"Element o'zining ota elementiga nisbatan joylashadi, agar ota element position: relative bo'lmasa, u butun sahifaga nisbatan joy oladi va sahifa oqimidan chiqib ketadi.",
"Elementlarni ko‘ndalang o‘q bo‘yicha tekislash uchun ishlatiladigan xususiyat.",
"::before va ::after nima uchun eng ko'p ishlatiladi?",
"Tashqi CSS faylini ulash uchun qaysi teg ishlatiladi?",
"Rasm qo'shish uchun qaysi teg ishlatiladi?",
"position: static qanday xususiyatga ega?",
"position: absolute element qaysi nuqtaga nisbatan joylashadi?",
"Matn ichida joylashadigan kichik elementlar (masalan, span, a, strong).",
"Ro'yxat elementi (bandi) uchun HTML tegi qaysi?",
"Forma elementlarini vertikal ravishda tartibli joylashtirish uchun keng tarqalgan usul?",
"Overlay yaratish uchun qaysi CSS kombinatsiyasi ishlatiladi?",
"Giperhavola tegi ichidagi manzil (link) yoziladigan atribut.",
"grid-template-rows xususiyati nimani belgilaydi?",
"Element burchaklarini yumaloqlash uchun ishlatiladigan CSS xususiyati.",
"<span> elementiga to'g'ridan-to'g'ri width: 200px berilsa, natija qanday bo'ladi?",
"flex-direction xususiyatining standart (default) qiymati?",
"Rasm qayerda joylashganini ko'rsatadigan atribut.",
"Giperhavolalar yaratish uchun qaysi teg ishlatiladi?",
"Elementning ichidagi kontentdan oldin virtual kontent qo'shadigan CSS psevdo-elementi.",
"width: 100% bilan max-width: 100% orasidagi farq?",
"Jadvaldagi sarlavha katakcha, qalin va markazlashtirilgan matn bilan.",
"CSS xususiyati bo'lib, elementning fon rangini belgilaydi."
]''')


def norm(s):
    return re.sub(r"\W+", "", s.lower())


async def main():
    async with AsyncSessionLocal() as db:
        courses = dict((await db.execute(select(Course.id, Course.title))).all())
        found = {}
        for model, column in ((LessonQuestion, LessonQuestion.question_text), (LessonVocabulary, LessonVocabulary.definition)):
            rows = await db.execute(select(column, Lesson.course_id).join(Lesson, Lesson.id == model.lesson_id))
            for text, course_id in rows.all():
                found.setdefault(norm(text), set()).add(course_id)
    by_course, missing = {}, []
    for number, q in enumerate(QUESTIONS, 1):
        ids = found.get(norm(q))
        if ids:
            by_course.setdefault(min(ids), []).append(number)
        else:
            missing.append(number)
    for course_id in sorted(by_course):
        nums = by_course[course_id]
        print(f"\n{courses[course_id]} - {len(nums)} ta: {', '.join(map(str, nums))}")
    print(f"\nBazada yo'q (qo'shimcha savollar) - {len(missing)} ta: {', '.join(map(str, missing))}")


asyncio.run(main())
