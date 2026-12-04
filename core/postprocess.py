"""下载后处理：PNG 转 JPEG、回写媒体创建日期与推文备注（best-effort，不抛异常）。"""
import os
import subprocess
import time

from .models import MediaItem


def _tweet_datetime(item: MediaItem):
    return time.localtime(item.tweet_msecs / 1000)


def convert_png_to_jpeg(png_path: str) -> str:
    """将 PNG 转为同名 JPEG 并删除原文件；失败时返回原路径。"""
    jpeg_path = os.path.splitext(png_path)[0] + '.jpg'
    try:
        from PIL import Image
        with Image.open(png_path) as img:
            img.convert('RGB').save(jpeg_path, 'JPEG')
        os.remove(png_path)
        return jpeg_path
    except Exception:
        if os.path.isfile(jpeg_path):
            try:
                os.remove(jpeg_path)
            except Exception:
                pass
        return png_path


def _set_image_metadata(path: str, item: MediaItem) -> None:
    try:
        import piexif
        dt = time.strftime('%Y:%m:%d %H:%M:%S', _tweet_datetime(item)).encode('utf-8')
        text = item.text or ''
        try:
            comment = b'ASCII\x00\x00\x00' + text.encode('ascii')
        except UnicodeEncodeError:
            comment = b'UNICODE\x00' + text.encode('utf-16')
        exif_dict = piexif.load(path)
        exif_dict['Exif'][piexif.ExifIFD.DateTimeOriginal] = dt
        exif_dict['Exif'][piexif.ExifIFD.DateTimeDigitized] = dt
        exif_dict['Exif'][piexif.ExifIFD.UserComment] = comment
        piexif.insert(piexif.dump(exif_dict), path)
    except Exception:
        pass


def _set_video_metadata(path: str, item: MediaItem) -> None:
    mod_time = time.strftime('%Y-%m-%d %H:%M:%S %Z', _tweet_datetime(item))
    command = [
        'exiftool',
        '-overwrite_original',
        f'-MediaCreateDate={mod_time}',
        f'-MediaModifyDate={mod_time}',
        f'-CreateDate={mod_time}',
        f'-ModifyDate={mod_time}',
        f'-Comment={item.text or ""}',
        path,
    ]
    try:
        subprocess.run(command, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except Exception:
        pass


def postprocess_media(item: MediaItem, path: str, *, image_format: str = 'orig') -> str:
    """按类型写日期；仅在请求 jpg 时把 PNG 转为 JPEG。返回最终文件路径。

    任何步骤失败都保持可继续。
    """
    convert = (image_format or 'orig').lower() == 'jpg' and path.lower().endswith('.png')
    final_path = convert_png_to_jpeg(path) if convert else path
    lower = final_path.lower()
    if lower.endswith('.mp4'):
        _set_video_metadata(final_path, item)
    elif lower.endswith(('.jpg', '.jpeg')):
        _set_image_metadata(final_path, item)
    return final_path
