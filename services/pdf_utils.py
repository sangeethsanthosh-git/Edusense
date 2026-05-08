from pypdf import PdfReader
from services.ocr_utils import ocr_scanned_pdf


def extract_text_from_pdf(file, min_text_length=50):
    """
    Extract text from PDF.
    If text is too small, fallback to OCR.
    """
    reader = PdfReader(file)
    extracted_text = []

    for page in reader.pages:
        page_text = page.extract_text()
        if page_text:
            extracted_text.append(page_text)

    text = "\n".join(extracted_text).strip()

    # 🔁 OCR fallback for scanned PDFs
    if len(text) < min_text_length:
        file.seek(0)  # IMPORTANT
        return ocr_scanned_pdf(file.read())

    return text
