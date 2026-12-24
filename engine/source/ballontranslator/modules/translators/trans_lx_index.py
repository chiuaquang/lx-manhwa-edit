"""LX adapter for public Index-Translate text API (no paid fallback)."""
from typing import List
from .base import BaseTranslator, register_translator
from ballontranslator.utils.lx_index_translation import MODEL_IDS, translate_index
from ballontranslator.utils.lx_series_dictionary import load_dictionary, prompt_for, exact_after_success


class _LXIndex(BaseTranslator):
    concate_text = False
    params = {'delay': 0.0}
    model_id = MODEL_IDS[0]

    def _setup_translator(self):
        self.lang_map.update({'Auto': 'auto', 'English': 'en',
                              '日本語': 'ja', '한국어': 'ko',
                              '简体中文': 'zh-CN', '繁體中文': 'zh-TW',
                              'Português': 'pt', 'Tiếng Việt': 'vi'})

    def _translate(self, src_list: List[str]) -> List[str]:
        out = []
        dictionary = load_dictionary()
        for i in range(0, len(src_list), 8):
            chunk = src_list[i:i+8]
            source = self.lang_map.get(self.lang_source, 'auto')
            translated=translate_index(chunk, self.model_id, source, prompt_for(chunk,dictionary))
            out.extend(exact_after_success(src,dst,dictionary) for src,dst in zip(chunk,translated))
        return out


@register_translator('lx_index_2b')
class LXIndex2B(_LXIndex):
    model_id = MODEL_IDS[0]


@register_translator('lx_index_9b')
class LXIndex9B(_LXIndex):
    model_id = MODEL_IDS[1]


@register_translator('lx_index_35b')
class LXIndex35B(_LXIndex):
    model_id = MODEL_IDS[2]
