import { API_URL } from '../../api/search/base';

// Public printable Full Stack certificate (backend renders the PDF).
export function fullStackCertPdfUrl(code, ru = false) {
    return `${API_URL}v1/fullstack/verify/${encodeURIComponent(code)}/pdf${ru ? '?lang=ru' : ''}`;
}
