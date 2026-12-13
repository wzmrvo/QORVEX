import { useState } from "react";
import { Download, FileText, Trash2, Upload } from "lucide-react";
import {
  analyzeDocumentDataApi,
  deleteDocumentApi,
  downloadGeneratedFileBlob,
  exportDocumentApi,
  generateStudyApi,
  uploadDocumentApi,
} from "../api";
import type { DocumentRecord, GeneratedFileRecord, ModelEntry, NoticeState } from "../types";

type DocumentsViewProps = {
  documents: DocumentRecord[];
  generatedFiles: GeneratedFileRecord[];
  activeProjectId: string | null;
  models: ModelEntry[];
  onRefresh: () => Promise<void>;
  onNotice: (n: NoticeState) => void;
};

const STUDY_MODES = [
  "reviewer",
  "summary",
  "topic_notes",
  "flashcards",
  "mcq",
  "identification",
  "enumeration",
  "true_false",
  "practice_exam",
];

const EXPORT_FORMATS = ["pdf", "docx", "xlsx", "csv", "pptx", "md", "txt"] as const;

export function DocumentsView({
  documents,
  generatedFiles,
  activeProjectId,
  models,
  onRefresh,
  onNotice,
}: DocumentsViewProps) {
  const [selectedDocId, setSelectedDocId] = useState<string | null>(documents[0]?.id || null);
  const [confidential, setConfidential] = useState(false);
  const [uploading, setUploading] = useState(false);

  const [studyMode, setStudyMode] = useState("reviewer");
  const [useAi, setUseAi] = useState(false);
  const [aiModelId, setAiModelId] = useState(models[0]?.model_id || "");
  const [working, setWorking] = useState(false);

  const [analysisJson, setAnalysisJson] = useState<string>("");
  const [editorTitle, setEditorTitle] = useState("QORVEX Study Reviewer");
  const [editorContent, setEditorContent] = useState("");
  const [structuredItems, setStructuredItems] = useState<Array<Record<string, unknown>>>([]);

  const selectedDoc = documents.find((d) => d.id === selectedDocId) || documents[0] || null;

  async function handleFileChange(event: React.ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;

    setUploading(true);
    try {
      const uploaded = await uploadDocumentApi(file, confidential, activeProjectId);
      await onRefresh();
      setSelectedDocId(uploaded.id);
      setEditorTitle(`${uploaded.filename} — Reviewer`);
      onNotice({ tone: "success", text: `Uploaded and parsed ${uploaded.filename}.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Upload failed." });
    } finally {
      setUploading(false);
    }
  }

  async function handleDelete(docId: string) {
    try {
      await deleteDocumentApi(docId);
      await onRefresh();
      if (selectedDocId === docId) setSelectedDocId(null);
      onNotice({ tone: "info", text: "Document deleted." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Delete failed." });
    }
  }

  async function handleAnalyzeData() {
    if (!selectedDoc) return;
    setWorking(true);
    try {
      const result = await analyzeDocumentDataApi(selectedDoc.id);
      setAnalysisJson(JSON.stringify(result, null, 2));
      onNotice({ tone: "success", text: "Spreadsheet/table analysis complete." });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Analysis failed." });
    } finally {
      setWorking(false);
    }
  }

  async function handleGenerateStudy() {
    if (!selectedDoc) return;
    setWorking(true);
    try {
      const res = await generateStudyApi(selectedDoc.id, {
        mode: studyMode,
        use_ai: useAi,
        model_id: useAi ? aiModelId : undefined,
      });
      setEditorTitle(res.title);
      setEditorContent(res.markdown);
      setStructuredItems(res.structured_items || []);
      onNotice({
        tone: "success",
        text: `Generated ${res.mode} (${res.generation_mode}). Edit below or export.`,
      });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Generation failed." });
    } finally {
      setWorking(false);
    }
  }

  async function handleExport(fmt: (typeof EXPORT_FORMATS)[number]) {
    if (!selectedDoc || !editorContent.trim()) {
      onNotice({ tone: "error", text: "Generate or enter content before exporting." });
      return;
    }
    setWorking(true);
    try {
      const saved = await exportDocumentApi(selectedDoc.id, {
        format: fmt,
        title: editorTitle.trim() || selectedDoc.filename,
        content: editorContent,
        structured_data: structuredItems,
      });
      await onRefresh();
      await downloadGeneratedFileBlob(saved.download_url, `${saved.title}.${saved.format}`);
      onNotice({ tone: "success", text: `Exported and downloaded ${fmt.toUpperCase()} file.` });
    } catch (err) {
      onNotice({ tone: "error", text: err instanceof Error ? err.message : "Export failed." });
    } finally {
      setWorking(false);
    }
  }

  return (
    <section className="secondary-view" aria-labelledby="docs-heading">
      <header className="view-header">
        <div>
          <h2 id="docs-heading" className="view-title">
            Document Intelligence
          </h2>
          <p className="view-subtitle">
            Upload PDF, DOCX, TXT, MD, XLSX, CSV, PPTX, or images. Parse safely without macros,
            analyze spreadsheets, generate grounded reviewers/exams, and export real files.
          </p>
        </div>

        <div className="upload-controls">
          <label className="checkbox-inline">
            <input
              type="checkbox"
              checked={confidential}
              onChange={(e) => setConfidential(e.target.checked)}
            />
            <span>Confidential</span>
          </label>
          <label className="send-btn upload-label">
            <Upload size={14} aria-hidden="true" />
            <span>{uploading ? "Uploading…" : "Upload Document"}</span>
            <input
              type="file"
              className="sr-only"
              disabled={uploading}
              onChange={(e) => void handleFileChange(e)}
            />
          </label>
        </div>
      </header>

      <div className="split-grid">
        <div className="panel-card">
          <h3 className="card-heading">Uploaded Library ({documents.length})</h3>
          {documents.length === 0 ? (
            <p className="muted-copy">No documents uploaded yet.</p>
          ) : (
            <div className="stack-list">
              {documents.map((doc) => (
                <div
                  key={doc.id}
                  className={`stack-row ${selectedDoc?.id === doc.id ? "selected" : ""}`}
                >
                  <button
                    type="button"
                    className="stack-row-btn"
                    onClick={() => setSelectedDocId(doc.id)}
                  >
                    <FileText size={14} aria-hidden="true" />
                    <span className="truncate-text">{doc.filename}</span>
                    <span className="mono-badge">{doc.status}</span>
                  </button>
                  <button
                    type="button"
                    className="row-action-btn danger"
                    aria-label={`Delete ${doc.filename}`}
                    onClick={() => void handleDelete(doc.id)}
                  >
                    <Trash2 size={13} aria-hidden="true" />
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>

        <div className="panel-card">
          <h3 className="card-heading">Generated Downloads ({generatedFiles.length})</h3>
          {generatedFiles.length === 0 ? (
            <p className="muted-copy">Exported PDF, DOCX, XLSX, CSV, PPTX, MD, and TXT files appear here.</p>
          ) : (
            <div className="stack-list">
              {generatedFiles.map((gf) => (
                <div key={gf.id} className="stack-row">
                  <div className="stack-row-info">
                    <span className="truncate-text">{gf.title}</span>
                    <span className="mono-badge">{gf.format.toUpperCase()}</span>
                  </div>
                  <button
                    type="button"
                    className="secondary-btn compact"
                    onClick={() =>
                      void downloadGeneratedFileBlob(
                        gf.download_url,
                        `${gf.title}.${gf.format}`
                      )
                    }
                  >
                    <Download size={13} aria-hidden="true" />
                    <span>Download</span>
                  </button>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {selectedDoc && (
        <div className="panel-card">
          <div className="info-card-top">
            <h3 className="card-heading">
              Workspace: {selectedDoc.filename}{" "}
              {selectedDoc.confidential && <span className="cost-tag">CONFIDENTIAL</span>}
            </h3>
            <span className="mono-badge">
              {selectedDoc.size_bytes} bytes · {selectedDoc.tables.length} tables
            </span>
          </div>

          {selectedDoc.warnings.length > 0 && (
            <div className="inline-callout" role="status">
              <span>{selectedDoc.warnings.join(" | ")}</span>
            </div>
          )}

          <div className="study-toolbar">
            <label htmlFor="study-mode-select" className="sr-only">
              Study Mode
            </label>
            <select
              id="study-mode-select"
              className="dark-select"
              value={studyMode}
              onChange={(e) => setStudyMode(e.target.value)}
            >
              {STUDY_MODES.map((m) => (
                <option key={m} value={m}>
                  {m.replace("_", " ")}
                </option>
              ))}
            </select>

            <label className="checkbox-inline">
              <input
                type="checkbox"
                checked={useAi}
                onChange={(e) => setUseAi(e.target.checked)}
              />
              <span>Use Authorized AI</span>
            </label>

            {useAi && (
              <select
                aria-label="Study AI Model"
                className="dark-select"
                value={aiModelId}
                onChange={(e) => setAiModelId(e.target.value)}
              >
                {models.map((m) => (
                  <option key={m.model_id} value={m.model_id}>
                    {m.display_name} ({m.access_status})
                  </option>
                ))}
              </select>
            )}

            <button
              type="button"
              className="send-btn"
              disabled={working}
              onClick={() => void handleGenerateStudy()}
            >
              {working ? "Working…" : "Generate Study Material"}
            </button>

            <button
              type="button"
              className="secondary-btn"
              disabled={working}
              onClick={() => void handleAnalyzeData()}
            >
              Analyze Tables/Data
            </button>
          </div>

          {analysisJson && (
            <pre className="code-preview" aria-label="Data analysis output">
              {analysisJson}
            </pre>
          )}

          <div className="field-group">
            <label htmlFor="export-title">Document Title</label>
            <input
              id="export-title"
              type="text"
              value={editorTitle}
              onChange={(e) => setEditorTitle(e.target.value)}
            />
          </div>

          <div className="field-group">
            <label htmlFor="export-content">
              Generated / Extracted Content (Editable before export)
            </label>
            <textarea
              id="export-content"
              rows={9}
              className="doc-editor"
              value={editorContent || selectedDoc.extracted_text}
              onChange={(e) => setEditorContent(e.target.value)}
            />
          </div>

          <div className="export-bar">
            <span className="muted-copy">Export as:</span>
            {EXPORT_FORMATS.map((fmt) => (
              <button
                key={fmt}
                type="button"
                className="secondary-btn compact"
                disabled={working}
                onClick={() => void handleExport(fmt)}
              >
                {fmt.toUpperCase()}
              </button>
            ))}
          </div>
        </div>
      )}
    </section>
  );
}
