import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import { ChevronLeft, ChevronRight, Download, X } from "lucide-react";
import { apiBlob, messageOf, paths } from "./api";
import { ErrorBox, Loading } from "./ui";

export type Source = {
  document_id: string;
  document_name?: string;
  page?: number | null;
};
const SourceContext = createContext<(source: Source) => void>(() => {});
/** Returns a function that opens an original document at a page. */
export const useSource = () => useContext(SourceContext);

export function SourceProvider({ children }: { children: ReactNode }) {
  const [source, setSource] = useState<Source | null>(null);
  const close = useCallback(() => setSource(null), []);
  return (
    <SourceContext.Provider value={setSource}>
      {children}
      {source && <Viewer source={source} close={close} />}
    </SourceContext.Provider>
  );
}

function Viewer({ source, close }: { source: Source; close: () => void }) {
  const isPdf = !/\.(txt|md)$/i.test(source.document_name || "");
  const [page, setPage] = useState(source.page || 1),
    [pages, setPages] = useState(0),
    [image, setImage] = useState(""),
    [content, setContent] = useState<string | null>(null),
    [error, setError] = useState("");
  useEffect(() => {
    let current = true,
      url = "";
    setError("");
    setImage("");
    apiBlob(
      isPdf
        ? paths.sourcePage(source.document_id, page)
        : paths.sourceFile(source.document_id),
    )
      .then(async (result) => {
        if (!isPdf) {
          const value = await result.blob.text();
          if (current) setContent(value);
          return;
        }
        if (!current) return;
        url = URL.createObjectURL(result.blob);
        setImage(url);
        setPages(result.pages);
      })
      .catch((e) => current && setError(messageOf(e)));
    return () => {
      current = false;
      if (url) URL.revokeObjectURL(url);
    };
  }, [source.document_id, page, isPdf]);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && close();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [close]);
  const download = async () => {
    try {
      const { blob } = await apiBlob(paths.sourceFile(source.document_id));
      const link = document.createElement("a");
      link.href = URL.createObjectURL(blob);
      link.download = source.document_name || "document";
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10_000);
    } catch (e) {
      setError(messageOf(e));
    }
  };
  return (
    <div
      className="modal-backdrop front"
      onMouseDown={(e) => e.target === e.currentTarget && close()}
    >
      <div
        className="source-viewer"
        role="dialog"
        aria-modal="true"
        aria-label="Original document"
      >
        <div className="source-bar">
          <b>{source.document_name || "Original document"}</b>
          {isPdf && (
            <>
              <button
                className="icon-btn pager"
                title="Previous page"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                <ChevronLeft size={16} />
              </button>
              <span>
                Page {page}
                {pages ? ` of ${pages}` : ""}
              </span>
              <button
                className="icon-btn pager"
                title="Next page"
                disabled={!pages || page >= pages}
                onClick={() => setPage(page + 1)}
              >
                <ChevronRight size={16} />
              </button>
            </>
          )}
          <button className="secondary-btn" onClick={() => void download()}>
            <Download size={14} /> Download
          </button>
          <button className="icon-btn" title="Close" autoFocus onClick={close}>
            <X size={18} />
          </button>
        </div>
        <div className="source-page">
          {error ? (
            <ErrorBox error={error} />
          ) : content !== null ? (
            <pre>{content}</pre>
          ) : image ? (
            <img
              src={image}
              alt={`Page ${page} of ${source.document_name || "the document"}`}
            />
          ) : (
            <Loading label="Opening the original document" />
          )}
        </div>
      </div>
    </div>
  );
}
