import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api";

export interface PageData<T> {
  data: T | null;
  loading: boolean;
  /** HTTP status of the last failure, 0 when the server was unreachable, null on success. */
  failedStatus: number | null;
  reload: () => void;
}

export function usePageData<T>(load: () => Promise<T>, onError: (e: unknown) => void, quiet404 = false): PageData<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(true);
  const [failedStatus, setFailedStatus] = useState<number | null>(null);

  const reload = useCallback(() => {
    setLoading(true);
    load()
      .then((d) => {
        setData(d);
        setFailedStatus(null);
      })
      .catch((e: unknown) => {
        const status = e instanceof ApiError ? e.status : 0;
        setFailedStatus(status);
        if (!(quiet404 && status === 404)) onError(e);
      })
      .finally(() => setLoading(false));
    // load and onError are stable: module functions or callbacks from App.
  }, []);

  useEffect(reload, [reload]);
  return { data, loading, failedStatus, reload };
}
