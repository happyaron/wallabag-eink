<?php

namespace Wallabag\CoreBundle\Event\Subscriber;

use Psr\Log\LoggerInterface;
use Symfony\Component\EventDispatcher\EventSubscriberInterface;
use Symfony\Component\HttpKernel\Event\ResponseEvent;
use Symfony\Component\HttpKernel\KernelEvents;
use Wallabag\CoreBundle\Entity\Entry;
use Wallabag\CoreBundle\Repository\EntryRepository;

final class WechatEpubSubscriber implements EventSubscriberInterface
{
    public function __construct(private EntryRepository $entries, private LoggerInterface $logger)
    {
    }

    public static function getSubscribedEvents(): array
    {
        // Let Wallabag authorize and export the entry before changing the response.
        return [KernelEvents::RESPONSE => ['onExport', 10]];
    }

    public function onExport(ResponseEvent $event): void
    {
        $response = $event->getResponse();
        $attributes = $event->getRequest()->attributes;
        if (!$response->isOk() || 'application/epub+zip' !== $response->headers->get('Content-Type')) {
            return;
        }
        $entry = match ($attributes->get('_route')) {
            'api_get_entry_export' => $attributes->get('entry'),
            'export_entry' => $this->entries->find($attributes->get('id')),
            default => null,
        };
        if (!$entry instanceof Entry || 'mp.weixin.qq.com' !== parse_url($entry->getUrl(), PHP_URL_HOST)) {
            return;
        }

        try {
            $body = $this->convert($response->getContent());
            $response->setContent($body);
            $response->headers->remove('Content-Length');
            $response->headers->remove('ETag');
        } catch (\RuntimeException $e) {
            $this->logger->warning('Keeping original Wallabag EPUB for entry {id}: {reason}', [
                'id' => $entry->getId(), 'reason' => $e->getMessage(),
            ]);
        }
    }

    private function convert(string $original): string
    {
        // Anonymous seekable files keep ZIP contents off the command line and avoid pipe deadlocks.
        $input = tmpfile();
        $output = tmpfile();
        if (!$input || !$output || fwrite($input, $original) !== strlen($original)) {
            throw new \RuntimeException('could not stage export');
        }
        rewind($input);
        $process = proc_open(
            ['/usr/bin/python3', '-I', '/opt/wechat-epub/wechat_epub.py', '--filter'],
            [$input, $output, ['file', '/dev/null', 'w']],
            $pipes,
            null,
            []
        );
        if (!$process || 0 !== proc_close($process)) {
            throw new \RuntimeException('unsupported export or converter failure');
        }
        rewind($output);
        $content = stream_get_contents($output);
        if (!$content) {
            throw new \RuntimeException('empty output');
        }

        return $content;
    }
}
