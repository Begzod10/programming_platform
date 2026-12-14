import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';

jest.mock('../api/search/base', () => ({ API_URL: 'http://test/api/', headers: () => ({}) }));

import TeamRussianEditor from '../views/teacher/teamprojects/TeamRussianEditor';

const team = { id: 7, project_title: 'Kitob javoni', project_title_ru: 'Книжная полка',
               project_description: 'Katalog', project_description_ru: null };

test('says when there is no Russian text', () => {
    render(<TeamRussianEditor team={{ ...team, project_title_ru: null }} request={jest.fn()} onSaved={jest.fn()} lang="uz" />);
    expect(screen.getByText(/ruscha matn yo'q/)).toBeInTheDocument();
});

test('opens prefilled and saves with PATCH', async () => {
    const request = jest.fn().mockResolvedValue({});
    const onSaved = jest.fn();
    render(<TeamRussianEditor team={team} request={request} onSaved={onSaved} lang="uz" />);
    fireEvent.click(screen.getByRole('button', { name: 'Ruscha matnni tahrirlash' }));
    const title = screen.getByLabelText('Loyiha nomi (ruscha)');
    expect(title).toHaveValue('Книжная полка');
    fireEvent.change(screen.getByLabelText('Tavsif (ruscha)'), { target: { value: 'Каталог' } });
    fireEvent.click(screen.getByRole('button', { name: 'Saqlash' }));
    await waitFor(() => expect(onSaved).toHaveBeenCalled());
    expect(request).toHaveBeenCalledWith('http://test/api/v1/team-projects/teams/7/russian', 'PATCH',
        JSON.stringify({ project_title_ru: 'Книжная полка', project_description_ru: 'Каталог' }), {});
});

test('a failed save shows an error and keeps the form open', async () => {
    render(<TeamRussianEditor team={team} request={jest.fn().mockRejectedValue(new Error('x'))} onSaved={jest.fn()} lang="ru" />);
    fireEvent.click(screen.getByRole('button', { name: 'Изменить русский текст' }));
    fireEvent.click(screen.getByRole('button', { name: 'Сохранить' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Не удалось сохранить');
});
