import pytesseract
from PIL import Image
from pdf2image import convert_from_bytes
import os

# ⚠️ Change this ONLY if your Tesseract path is different
pytesseract.pytesseract.tesseract_cmd = r"C:\Program Files\Tesseract-OCR\tesseract.exe"


def ocr_image(image: Image.Image) -> str:
    # Convert to grayscale
    gray = image.convert("L")

    # Increase contrast
    gray = gray.point(lambda x: 0 if x < 140 else 255, '1')

    return pytesseract.image_to_string(gray, lang="eng")


def ocr_scanned_pdf(pdf_bytes: bytes, max_pages=5) -> str:
    """
    Convert scanned PDF pages to images and run OCR.
    Limits pages for performance.
    """
    images = convert_from_bytes(pdf_bytes)
    text = []

    for i, img in enumerate(images):
        if i >= max_pages:
            break
        page_text = ocr_image(img)
        if page_text.strip():
            text.append(page_text)

    return "\n".join(text).strip()
