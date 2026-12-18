# Wallabag 2.6.19. Use the same release as the database already runs.
ARG WALLABAG_IMAGE=wallabag/wallabag@sha256:957dd984804462367132482c37d7bd1512cabe8a9503ec22e06efddc2872942b
FROM ${WALLABAG_IMAGE}

RUN apk add --no-cache py3-pillow && python3 -c 'from PIL import features; assert features.check("webp")'
COPY wechat_epub.py book.css /opt/wechat-epub/
COPY WechatEpubSubscriber.php /var/www/wallabag/src/Wallabag/CoreBundle/Event/Subscriber/
RUN php -l src/Wallabag/CoreBundle/Event/Subscriber/WechatEpubSubscriber.php
