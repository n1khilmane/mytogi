import { cn } from '@/lib/utils';
import ReactMarkdown from 'react-markdown';

interface ChatBubbleProps {
  role: 'user' | 'assistant' | 'tool';
  content: string;
  isStreaming?: boolean;
}

export function ChatBubble({ role, content, isStreaming }: ChatBubbleProps) {
  const isUser = role === 'user';

  return (
    <div className={cn('px-4 py-1.5 overflow-hidden', isUser ? 'flex justify-end' : '')}>
      <div
        className={cn(
          'text-[13px] leading-relaxed min-w-0',
          isUser
            ? 'max-w-[80%] rounded-2xl rounded-br-md bg-togi-violet text-white px-3.5 py-2'
            : 'text-foreground',
        )}
      >
        <div className="break-words overflow-hidden" style={{ overflowWrap: 'anywhere' }}>
          {isUser ? (
            <span className="whitespace-pre-wrap">{content}</span>
          ) : (
            <ReactMarkdown
              components={{
                p: ({ children }) => <p className="mb-2.5 last:mb-0">{children}</p>,
                strong: ({ children }) => <strong className="font-semibold text-foreground">{children}</strong>,
                ul: ({ children }) => <ul className="list-disc list-outside ml-4 mb-2.5 space-y-1">{children}</ul>,
                ol: ({ children }) => <ol className="list-decimal list-outside ml-4 mb-2.5 space-y-1">{children}</ol>,
                li: ({ children }) => <li className="pl-0.5 text-[13px]">{children}</li>,
                h1: ({ children }) => <h1 className="text-sm font-semibold mb-1.5 text-foreground">{children}</h1>,
                h2: ({ children }) => <h2 className="text-[13px] font-semibold mb-1 text-foreground">{children}</h2>,
                h3: ({ children }) => <h3 className="text-[13px] font-medium mb-1 text-foreground">{children}</h3>,
                a: ({ href, children }) => (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-togi-violet hover:underline underline-offset-2"
                  >
                    {children}
                  </a>
                ),
                code: ({ children }) => (
                  <code className="bg-muted/70 px-1.5 py-0.5 rounded-md text-xs font-mono text-foreground">{children}</code>
                ),
                hr: () => <hr className="my-3 border-border/40" />,
                // Never load images: assistant text can echo attacker-written email content,
                // and an auto-loading image URL would send data to that host. Show the alt text.
                img: ({ alt }) => <span>{alt}</span>,
              }}
            >
              {content}
            </ReactMarkdown>
          )}
          {isStreaming && !content && (
            <span className="inline-flex gap-1 py-1">
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: '0ms' }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: '150ms' }} />
              <span className="w-1.5 h-1.5 rounded-full bg-muted-foreground/40 animate-bounce" style={{ animationDelay: '300ms' }} />
            </span>
          )}
          {isStreaming && content && (
            <span className="inline-block w-[3px] h-3.5 bg-togi-violet/60 ml-0.5 animate-pulse rounded-full align-text-bottom" />
          )}
        </div>
      </div>
    </div>
  );
}
