import { isValidElement, useMemo, useState, type ReactNode } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import cpp from "highlight.js/lib/languages/cpp";
import csharp from "highlight.js/lib/languages/csharp";
import css from "highlight.js/lib/languages/css";
import diff from "highlight.js/lib/languages/diff";
import go from "highlight.js/lib/languages/go";
import java from "highlight.js/lib/languages/java";
import javascript from "highlight.js/lib/languages/javascript";
import json from "highlight.js/lib/languages/json";
import markdown from "highlight.js/lib/languages/markdown";
import powershell from "highlight.js/lib/languages/powershell";
import python from "highlight.js/lib/languages/python";
import rust from "highlight.js/lib/languages/rust";
import sql from "highlight.js/lib/languages/sql";
import typescript from "highlight.js/lib/languages/typescript";
import xml from "highlight.js/lib/languages/xml";
import yaml from "highlight.js/lib/languages/yaml";
import { Check, ChevronDown, ChevronUp, Copy, FileCode } from "lucide-react";

hljs.registerLanguage("bash", bash);
hljs.registerLanguage("cpp", cpp);
hljs.registerLanguage("csharp", csharp);
hljs.registerLanguage("css", css);
hljs.registerLanguage("diff", diff);
hljs.registerLanguage("go", go);
hljs.registerLanguage("java", java);
hljs.registerLanguage("javascript", javascript);
hljs.registerLanguage("json", json);
hljs.registerLanguage("markdown", markdown);
hljs.registerLanguage("powershell", powershell);
hljs.registerLanguage("python", python);
hljs.registerLanguage("rust", rust);
hljs.registerLanguage("sql", sql);
hljs.registerLanguage("typescript", typescript);
hljs.registerLanguage("xml", xml);
hljs.registerLanguage("yaml", yaml);

const LANGUAGE_ALIASES: Record<string, string> = {
  py: "python",
  js: "javascript",
  jsx: "javascript",
  ts: "typescript",
  tsx: "typescript",
  sh: "bash",
  shell: "bash",
  zsh: "bash",
  ps1: "powershell",
  pwsh: "powershell",
  html: "xml",
  svg: "xml",
  yml: "yaml",
  md: "markdown",
  "c++": "cpp",
  cs: "csharp",
  rs: "rust",
};

const COLLAPSE_LINE_THRESHOLD = 18;

type MarkdownMessageProps = {
  content: string;
  canApplyToProject?: boolean;
  onReviewApplyCode?: (code: string, pathHint: string, language: string) => void;
};

type CodeBlockProps = {
  code: string;
  language: string;
  canApplyToProject?: boolean;
  onReviewApplyCode?: (code: string, pathHint: string, language: string) => void;
};

function normalizeLanguage(rawLang: string): string {
  const cleaned = rawLang.trim().toLowerCase();
  if (!cleaned) return "";
  return LANGUAGE_ALIASES[cleaned] || cleaned;
}

function detectPathHint(code: string): string {
  const firstLine = (code.split("\n")[0] || "").trim();
  const match = firstLine.match(/^(?:\/\/|#|--|\/\*)\s*([A-Za-z0-9_./-]+\.[A-Za-z0-9]+)\s*(?:\*\/)?$/);
  return match ? match[1] : "";
}

function extractText(node: ReactNode): string {
  if (typeof node === "string" || typeof node === "number") return String(node);
  if (Array.isArray(node)) return node.map(extractText).join("");
  if (isValidElement<{ children?: ReactNode }>(node)) {
    return extractText(node.props.children);
  }
  return "";
}

function CodeBlock({ code, language, canApplyToProject, onReviewApplyCode }: CodeBlockProps) {
  const [copied, setCopied] = useState(false);
  const [expanded, setExpanded] = useState(false);

  const lines = useMemo(() => code.split("\n"), [code]);
  const isCollapsible = lines.length > COLLAPSE_LINE_THRESHOLD;

  const { highlightedHtml, displayLanguage } = useMemo(() => {
    const normalized = normalizeLanguage(language);
    if (normalized && hljs.getLanguage(normalized)) {
      const res = hljs.highlight(code, { language: normalized, ignoreIllegals: true });
      return { highlightedHtml: res.value, displayLanguage: normalized };
    }
    const auto = hljs.highlightAuto(code);
    return {
      highlightedHtml: auto.value,
      displayLanguage: normalized || auto.language || "text",
    };
  }, [code, language]);

  const handleCopyCode = async () => {
    try {
      await navigator.clipboard.writeText(code);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1600);
    } catch {
      // Clipboard write unavailable in this context
    }
  };

  return (
    <div className="md-code-block">
      <div className="md-code-header">
        <div className="md-code-meta">
          <span className="md-code-lang">{displayLanguage}</span>
          <span className="md-code-lines">{lines.length} lines</span>
        </div>
        <div className="md-code-actions">
          {canApplyToProject && onReviewApplyCode && (
            <button
              type="button"
              className="code-action-btn"
              onClick={() => onReviewApplyCode(code, detectPathHint(code), displayLanguage)}
            >
              <FileCode size={12} aria-hidden="true" />
              <span>Review &amp; Apply</span>
            </button>
          )}
          <button
            type="button"
            className="code-copy-btn"
            aria-label="Copy code block"
            onClick={() => void handleCopyCode()}
          >
            {copied ? (
              <>
                <Check size={12} aria-hidden="true" />
                <span>Copied</span>
              </>
            ) : (
              <>
                <Copy size={12} aria-hidden="true" />
                <span>Copy</span>
              </>
            )}
          </button>
        </div>
      </div>

      <div className={`md-code-scroll ${isCollapsible && !expanded ? "code-collapsed" : ""}`}>
        <pre className="md-code-pre">
          <code
            className={`hljs language-${displayLanguage}`}
            dangerouslySetInnerHTML={{ __html: highlightedHtml }}
          />
        </pre>
      </div>

      {isCollapsible && (
        <button
          type="button"
          className="code-expand-btn"
          onClick={() => setExpanded((prev) => !prev)}
        >
          {expanded ? (
            <>
              <ChevronUp size={13} aria-hidden="true" />
              <span>Collapse</span>
            </>
          ) : (
            <>
              <ChevronDown size={13} aria-hidden="true" />
              <span>Expand ({lines.length} lines)</span>
            </>
          )}
        </button>
      )}
    </div>
  );
}

export function MarkdownMessage({
  content,
  canApplyToProject,
  onReviewApplyCode,
}: MarkdownMessageProps) {
  return (
    <div className="md-root">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          pre({ children }) {
            if (isValidElement<{ className?: string; children?: ReactNode }>(children)) {
              const className = children.props.className || "";
              const match = /language-([^\s]+)/.exec(className);
              const rawCode = extractText(children.props.children).replace(/\n$/, "");
              return (
                <CodeBlock
                  code={rawCode}
                  language={match ? match[1] : ""}
                  canApplyToProject={canApplyToProject}
                  onReviewApplyCode={onReviewApplyCode}
                />
              );
            }
            return <pre className="md-code-pre">{children}</pre>;
          },
          code({ className, children, ...props }) {
            return (
              <code className={className ? `md-inline-code ${className}` : "md-inline-code"} {...props}>
                {children}
              </code>
            );
          },
          a({ href, children }) {
            return (
              <a
                href={href}
                className="md-link"
                target="_blank"
                rel="noopener noreferrer"
              >
                {children}
              </a>
            );
          },
          table({ children }) {
            return (
              <div className="md-table-wrap">
                <table className="md-table">{children}</table>
              </div>
            );
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  );
}
