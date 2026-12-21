// Team-project endpoints answer in Uzbek only. On a Russian UI the student
// page maps the known messages to Russian here; an unknown message is shown
// as it came (better than hiding the reason). Keys must match the backend
// text exactly (app/api/v1/endpoints/team_project.py).
const RU = {
    'Vazifa topilmadi': 'Задание не найдено',
    'Jamoa topilmadi': 'Команда не найдена',
    'Bu vazifa sizga tegishli emas': 'Это задание назначено не вам',
    'Havola yoki fayl kerak': 'Нужна ссылка или файл',
    'Bu vazifa allaqachon tasdiqlangan': 'Это задание уже подтверждено',
    "GitHub havolasi noto'g'ri": 'Неверная ссылка на GitHub',
    'Oldingi topshiriq hali tekshirilmoqda — natijani kuting': 'Предыдущая сдача ещё проверяется — дождитесь результата',
    'Bu vazifa hozir qayta tekshiruvni kutmayapti': 'Это задание сейчас не ждёт повторной проверки',
    "Bu GitHub repo boshqa o'quvchi tomonidan allaqachon topshirilgan — o'zingizning repongizni yuboring":
        'Этот репозиторий GitHub уже сдал другой ученик — отправьте свой репозиторий',
    "Fayl havolasi noto'g'ri — ZIP faylni qaytadan yuklang": 'Неверная ссылка на файл — загрузите ZIP заново',
    "Bu ZIP fayl boshqa topshiriqqa tegishli — o'z faylingizni yuklang": 'Этот ZIP относится к другой сдаче — загрузите свой файл',
    'Faqat ZIP fayl!': 'Только ZIP-файл!',
    "ZIP fayl bo'sh!": 'ZIP-файл пустой!',
    'ZIP fayl 15MB dan katta!': 'ZIP-файл больше 15 МБ!',
    "ZIP ichida fayl yo'q!": 'В ZIP нет файлов!',
    "Noto'g'ri ZIP fayl!": 'Повреждённый ZIP-файл!',
    'Faqat jamoa integratori yakunlashi mumkin': 'Завершить проект может только интегратор команды',
    'Jamoa allaqachon yakunlangan': 'Команда уже завершила проект',
    'Jamoa yopilgan': 'Команда закрыта',
    'Barcha vazifalar tasdiqlanmagan': 'Подтверждены не все задания',
    'Yakuniy loyiha uchun GitHub havolasini kiriting (https://github.com/...) yoki ZIP fayl yuklang':
        'Укажите ссылку на GitHub для финального проекта (https://github.com/...) или загрузите ZIP-файл',
    'GitHub havolasi yoki ZIP fayldan faqat bittasini yuboring':
        'Отправьте что-то одно: ссылку на GitHub или ZIP-файл',
    "GitHub repozitoriy topilmadi yoki yopiq (private). Uni public qiling va qayta urinib ko'ring.":
        'Репозиторий GitHub не найден или закрыт (private). Сделайте его публичным и попробуйте снова.',
    'Baholash faqat jamoa yakunlangandan keyin mumkin': 'Оценивать можно только после завершения проекта командой',
    "Siz bu jamoa a'zosi emassiz": 'Вы не участник этой команды',
    "O'zingizni baholay olmaysiz": 'Нельзя оценивать себя',
};

// Messages that carry a variable part or span several lines: matched by prefix.
const RU_PREFIX = [
    ['Repo topilmadi yoki private.', 'Репозиторий не найден или закрыт (private). Сделайте его публичным (Public) в настройках GitHub и отправьте ссылку ещё раз'],
    ["ZIP'da o'qiladigan kod fayli yo'q", 'В ZIP нет файлов с кодом (только картинки/бинарные файлы). Заархивируйте сами файлы кода (.html, .css, .js и т. п.).'],
    ['Qayta urinish uchun', 'Повторить проверку можно через несколько минут'],
];

export function localizeTeamProjectError(message, ru) {
    if (!ru || typeof message !== 'string') return message;
    if (RU[message]) return RU[message];
    const hit = RU_PREFIX.find(([prefix]) => message.startsWith(prefix));
    return hit ? hit[1] : message;
}
