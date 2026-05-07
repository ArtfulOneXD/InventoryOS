from .base import *  # noqa: F403

DEBUG = False

# No SSL on bare IP — omit all HTTPS enforcement
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
SECURE_SSL_REDIRECT = False
SECURE_BROWSER_XSS_FILTER = True
SECURE_CONTENT_TYPE_NOSNIFF = True
