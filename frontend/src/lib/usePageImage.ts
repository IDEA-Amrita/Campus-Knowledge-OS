import { useEffect, useState } from "react";
import { request } from "@/lib/api";

interface Loaded {
  key: string;
  image?: string;
  error?: string;
}

/** One original page, or a region of it ("x0,y0,x1,y1"), as a picture. The address needs a sign-in, so it can't be used in an img tag directly. */
export function usePageImage(documentId: string, page: number, region?: string) {
  const path = `/documents/${documentId}/page/${page}${region ? `?scale=3&bbox=${region}` : ""}`;
  const [loaded, setLoaded] = useState<Loaded | null>(null);

  useEffect(() => {
    const loading = new AbortController();
    let url: string | null = null;
    request(path, { signal: loading.signal })
      .then((response) => response.blob())
      .then((picture) => {
        if (loading.signal.aborted) return;
        url = URL.createObjectURL(picture);
        setLoaded({ key: path, image: url });
      })
      .catch((problem: Error) => !loading.signal.aborted && setLoaded({ key: path, error: problem.message }));
    return () => {
      loading.abort();
      if (url) URL.revokeObjectURL(url);
    };
  }, [path]);

  // The page before stays out of sight while the next one loads.
  return loaded?.key === path ? { image: loaded.image, error: loaded.error } : {};
}
