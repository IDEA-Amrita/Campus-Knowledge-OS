import { useEffect, useState } from "react";
import { request } from "@/lib/api";

interface Loaded {
  key: string;
  image?: string;
  error?: string;
}

/** One original page as a picture. The address needs a sign-in, so it can't be used in an img tag directly. */
export function usePageImage(documentId: string, page: number) {
  const key = `${documentId}/${page}`;
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    const loading = new AbortController();
    let url: string | null = null;
    request(`/documents/${documentId}/page/${page}`, { signal: loading.signal })
      .then((response) => response.blob())
      .then((picture) => {
        if (loading.signal.aborted) return;
        url = URL.createObjectURL(picture);
        setLoaded({ key, image: url });
      })
      .catch((problem: Error) => !loading.signal.aborted && setLoaded({ key, error: problem.message }));
    return () => {
      loading.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [documentId, page, key]);

  // The page before stays out of sight while the next one loads.
  return loaded?.key === key ? { image: loaded.image, error: loaded.error } : {};
}
