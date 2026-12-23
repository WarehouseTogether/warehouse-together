import React from 'react'
import ReactMarkdown from 'react-markdown'

type MarkdownTextProps = {
  children: string
  className?: string
}

export default function MarkdownText({ children, className = '' }: MarkdownTextProps) {
  return (
    <div className="handset-md space-y-3 [&_code]:rounded [&_code]:bg-slate-100 [&_code]:px-1 [&_em]:italic">
      <ReactMarkdown
        components={{
          p: ({ node: _node, ...props }) => (
            <p {...props} className={`m-0 whitespace-pre-line ${className || 'leading-relaxed'}`} />
          ),
          strong: ({ node: _node, ...props }) => <strong {...props} className="font-bold" />,
          ul: ({ node: _node, ...props }) => <ul {...props} className={`list-disc pl-6 text-left ${className}`} />,
          ol: ({ node: _node, ...props }) => <ol {...props} className={`list-decimal pl-6 text-left ${className}`} />,
          li: ({ node: _node, ...props }) => <li {...props} className={className || 'leading-relaxed'} />,
        }}
      >
        {children}
      </ReactMarkdown>
    </div>
  )
}
