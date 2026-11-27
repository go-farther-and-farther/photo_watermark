"""参数卡的显示选项与用户模板。"""
import json
from dataclasses import dataclass


CARD_FIELDS = {
    'camera': '相机名', 'lens': '镜头', 'parameters': '曝光参数',
    'date': '拍摄日期', 'signature': '签名', 'logo': 'Logo',
}
THEMES = {'auto': '随样式', 'light': '浅色', 'dark': '深色'}
DEFAULT_FIELDS = ('camera', 'parameters', 'signature', 'logo')


@dataclass(frozen=True)
class CardOptions:
    fields: tuple[str, ...] = DEFAULT_FIELDS
    manual_camera: str = ''
    theme: str = 'auto'

    @classmethod
    def from_dict(cls, data):
        if not isinstance(data, dict):
            return cls()
        selected = data.get('fields', DEFAULT_FIELDS)
        if not isinstance(selected, (list, tuple)):
            selected = DEFAULT_FIELDS
        theme = data.get('theme')
        return cls(tuple(key for key in CARD_FIELDS if key in selected),
                   str(data.get('manual_camera', '') or '')[:100].strip(),
                   theme if isinstance(theme, str) and theme in THEMES else 'auto')

    def to_dict(self):
        return {'fields': list(self.fields), 'manual_camera': self.manual_camera, 'theme': self.theme}

    def camera(self, exif):
        return ((exif.get('camera') or '').strip() or self.manual_camera) if 'camera' in self.fields else ''


def load_card_settings(encoded):
    """读旧版本或损坏的配置时回到原参数卡布局。"""
    try:
        prefs = json.loads(encoded)
        if not isinstance(prefs, dict):
            raise ValueError('参数卡配置需要对象')
        templates = prefs.get('templates', {})
        return CardOptions.from_dict(prefs.get('current')), templates if isinstance(templates, dict) else {}
    except (TypeError, ValueError):
        return CardOptions(), {}
