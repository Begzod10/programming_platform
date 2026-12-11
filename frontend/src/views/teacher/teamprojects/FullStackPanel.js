import React, { useState } from 'react';
import { useTranslation } from '../../../i18n/useTranslation';
import FullStackRating from './FullStackRating';
import FullStackDefenses from './FullStackDefenses';
import FullStackCapstones from './FullStackCapstones';

// "Full Stack" tab of the teacher team-projects page: rating | capstones | defenses | certificates.
const TABS = [
    ['rating', 'Reyting', 'Рейтинг'],
    ['capstones', 'Capstone', 'Capstone'],
    ['defenses', 'Himoyalar', 'Защиты'],
    ['certificates', 'Sertifikatlar', 'Сертификаты'],
];

const FullStackPanel = () => {
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [tab, setTab] = useState('rating');
    return (
        <div className="ttp-fullstack-panel">
            <div className="ttp-tabs ttp-subtabs" role="tablist">
                {TABS.map(([key, uz, r]) => (
                    <button key={key} role="tab" aria-selected={tab === key}
                        className={`ttp-tab${tab === key ? ' ttp-tab--on' : ''}`} onClick={() => setTab(key)}>
                        {ru ? r : uz}
                    </button>
                ))}
            </div>
            {tab === 'rating' ? <FullStackRating />
                : tab === 'capstones' ? <FullStackCapstones />
                : <FullStackDefenses key={tab} show={tab} />}
        </div>
    );
};

export default FullStackPanel;
