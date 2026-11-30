import uuid
from pathlib import Path
from PIL import Image, ImageOps
from fastapi import UploadFile, HTTPException

from app.config import settings

UPLOAD_DIR = Path(settings.UPLOAD_DIR)
UPLOAD_DIR.mkdir(exist_ok=True)

ALLOWED_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp"}
MAX_SIZE = settings.MAX_UPLOAD_SIZE  # 5MB

async def save_image(file: UploadFile, folder: str = "products") -> str:
    """이미지 저장"""
    # 확장자 확인
    ext = Path(file.filename or "").suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "지원하지 않는 이미지 형식입니다")

    # 파일 크기 확인 (한도보다 1바이트만 더 읽어 보면 초과 여부를 알 수 있음)
    content = await file.read(MAX_SIZE + 1)
    if len(content) > MAX_SIZE:
        raise HTTPException(400, f"파일 크기는 {MAX_SIZE // 1024 // 1024}MB 이하여야 합니다")

    # 고유 파일명 생성 (아래에서 JPEG로 저장하므로 확장자도 .jpg)
    filename = f"{uuid.uuid4().hex}.jpg"

    # 폴더 생성
    folder_path = UPLOAD_DIR / folder
    folder_path.mkdir(exist_ok=True)

    # 파일 저장
    file_path = folder_path / filename
    with open(file_path, "wb") as f:
        f.write(content)

    # 이미지 최적화
    optimize_image(file_path)

    return f"/uploads/{folder}/{filename}"

def optimize_image(file_path: Path, max_width: int = 1200) -> None:
    """이미지 최적화 (리사이즈, 압축). 이미지를 읽을 수 없으면 파일을 지우고 400"""
    try:
        with Image.open(file_path) as img:
            # EXIF 방향 정보 적용
            img = ImageOps.exif_transpose(img)

            # 너무 크면 리사이즈
            if img.width > max_width:
                ratio = max_width / img.width
                new_height = int(img.height * ratio)
                img = img.resize((max_width, new_height), Image.LANCZOS)

            # JPEG는 투명을 표현하지 못하므로 투명한 부분은 흰색으로 채움
            if img.mode in ('RGBA', 'LA', 'P'):
                img = img.convert('RGBA')
                background = Image.new('RGB', img.size, 'white')
                background.paste(img, mask=img.getchannel('A'))
                img = background
            elif img.mode != 'RGB':
                img = img.convert('RGB')

            # 압축 저장
            img.save(file_path, "JPEG", quality=85, optimize=True)
    except Exception:
        # 이미지가 아닌 파일이면 저장된 파일을 남기지 않고 오류로 돌려보냄
        file_path.unlink(missing_ok=True)
        raise HTTPException(400, "이미지를 읽을 수 없습니다")

def delete_image(url: str) -> bool:
    """이미지 삭제"""
    if not url.startswith("/uploads/"):
        return False

    file_path = Path(url.replace("/uploads/", str(UPLOAD_DIR) + "/"))
    if file_path.exists():
        file_path.unlink()
        return True
    return False

def create_thumbnail(file_path: Path, size: tuple = (300, 300)) -> str:
    """썸네일 생성"""
    thumb_dir = file_path.parent / "thumbs"
    thumb_dir.mkdir(exist_ok=True)

    thumb_path = thumb_dir / file_path.name

    with Image.open(file_path) as img:
        img.thumbnail(size)
        img.save(thumb_path, "JPEG", quality=80)

    return str(thumb_path)
