from io import BytesIO
from statistics import median
from threading import Lock

from PIL import Image, ImageOps, UnidentifiedImageError
from rapidocr_onnxruntime import RapidOCR

from backend.agent.hebei.conversation import FieldName, score_values
from backend.agent.hebei.models import WorkflowError

MAX_UPLOAD_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 24_000_000
_engine = None
_engine_lock = Lock()


def read_scorecard(data: bytes) -> dict[FieldName, set[int]]:
    try:
        with Image.open(BytesIO(data)) as image:
            if image.format not in {"JPEG", "PNG", "WEBP"}:
                raise WorkflowError("请选择 JPEG、PNG 或 WebP 成绩单照片。", 415)
            if image.width * image.height > MAX_PIXELS:
                raise WorkflowError("照片分辨率过高，请缩小后重试。", 413)
            normalized = ImageOps.exif_transpose(image).convert("RGB")
            normalized.thumbnail((2200, 2200))
            buffer = BytesIO()
            normalized.save(buffer, format="PNG")
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as error:
        raise WorkflowError("无法打开这张照片，请换一张清晰图片。", 422) from error

    global _engine
    try:
        with _engine_lock:
            if _engine is None:
                _engine = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
            boxes, _ = _engine(buffer.getvalue())
    except (RuntimeError, ValueError, OSError) as error:
        raise WorkflowError("本机文字识别暂不可用，仍可通过对话或手动录入。", 502) from error

    # Join detections on the same visual line, including label/value boxes
    # that the OCR engine detects separately.
    tokens = []
    for corners, text, confidence in boxes or []:
        if float(confidence) >= 0.60:
            x = min(point[0] for point in corners)
            top = min(point[1] for point in corners)
            bottom = max(point[1] for point in corners)
            tokens.append(((top + bottom) / 2, x, bottom - top, text))
    if not tokens:
        return {}
    tolerance = max(4, median(token[2] for token in tokens) * 0.45)
    lines = []
    for token in sorted(tokens):
        if not lines or token[0] - lines[-1][0][0] > tolerance:
            lines.append([])
        lines[-1].append(token)
    return score_values("\n".join(
        "  ".join(token[3] for token in sorted(line, key=lambda token: token[1]))
        for line in lines
    ))
