"""Validate and normalize listing photos; original filenames/metadata are not stored."""
from io import BytesIO
import warnings

from fastapi import HTTPException, UploadFile
from PIL import Image, ImageOps, UnidentifiedImageError
from pillow_heif import register_heif_opener

register_heif_opener()
MAX_UPLOAD_BYTES = 10 * 1024 * 1024
MAX_PIXELS = 40_000_000
SUPPORTED = {'JPEG', 'PNG', 'WEBP', 'GIF', 'BMP', 'TIFF', 'HEIF', 'AVIF'}


def read_photo(upload: UploadFile) -> bytes:
    """Read at most 10 MB, orient the first frame, and store a metadata-free JPEG."""
    try:
        raw = upload.file.read(MAX_UPLOAD_BYTES + 1)
        if len(raw) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, 'Choose an image smaller than 10 MB')
        if not raw:
            raise HTTPException(422, 'The selected image is empty')
        with warnings.catch_warnings():
            warnings.simplefilter('error', Image.DecompressionBombWarning)
            with Image.open(BytesIO(raw)) as source:
                if source.format not in SUPPORTED:
                    raise HTTPException(422, 'Use JPEG, PNG, WebP, GIF, BMP, TIFF, HEIC/HEIF, or AVIF')
                if source.width * source.height > MAX_PIXELS:
                    raise HTTPException(422, 'Choose an image with no more than 40 megapixels')
                oriented = ImageOps.exif_transpose(source)
                oriented.thumbnail((2400, 2400), Image.Resampling.LANCZOS)
                rgba = oriented.convert('RGBA')
                clean = Image.new('RGB', rgba.size, 'white')
                clean.paste(rgba, mask=rgba.getchannel('A'))
                output = BytesIO()
                clean.save(output, format='JPEG', quality=88, optimize=True)
                return output.getvalue()
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError,
            Image.DecompressionBombWarning, Image.DecompressionBombError) as exc:
        raise HTTPException(422, 'This file could not be read as an image. Choose a valid supported photo.') from exc
    finally:
        upload.file.close()
