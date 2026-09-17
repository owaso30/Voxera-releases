"""core/i18n.py のテスト"""
from core.i18n import tr, set_locale, get_locale, UI_LANGUAGES


def test_default_locale_is_en():
    set_locale('en')
    assert get_locale() == 'en'


def test_tr_returns_japanese():
    set_locale('en')
    assert tr('app.name') == 'Voxera'
    assert '準備完了' in tr('app.ready', hotkey='Win+Shift')


def test_tr_placeholder_substitution():
    set_locale('en')
    result = tr('msg.key_saved', key='GROQ_API_KEY')
    assert 'GROQ_API_KEY' in result


def test_tr_missing_key_returns_key():
    set_locale('en')
    assert tr('nonexistent.key') == 'nonexistent.key'


def test_set_locale_unknown_falls_back():
    set_locale('xx')
    assert get_locale() == 'en'


def test_ui_languages_english_only():
    assert list(UI_LANGUAGES.keys()) == ['en']
    assert UI_LANGUAGES['en'] == 'English'
