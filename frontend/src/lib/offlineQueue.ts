// Owner: Darshan. Verifications captured without a network (D6.1). Kept in IndexedDB: a phone photo does not fit in localStorage.
export interface OfflineVerification {
  id?: number;
  cluster_id: string;
  grade: string;
  moisture_pct: string;
  notes: string;
  photo: Blob;
  photo_name: string;
  queued_at: string;
  lat?: string;
  lon?: string;
  accuracy_m?: string;
  captured_at: string;
}

const STORE = "verifications";

function run<T>(mode: IDBTransactionMode, op: (s: IDBObjectStore) => IDBRequest<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    const open = indexedDB.open("annadata-offline", 1);
    open.onupgradeneeded = () => open.result.createObjectStore(STORE, { keyPath: "id", autoIncrement: true });
    open.onerror = () => reject(open.error);
    open.onsuccess = () => {
      const tx = open.result.transaction(STORE, mode);
      const req = op(tx.objectStore(STORE));
      tx.oncomplete = () => { open.result.close(); resolve(req.result); };
      tx.onerror = tx.onabort = () => { open.result.close(); reject(tx.error); };
    };
  });
}

export const queueAll = () => run<OfflineVerification[]>("readonly", (s) => s.getAll() as IDBRequest<OfflineVerification[]>);
export const queueAdd = (item: OfflineVerification) => run("readwrite", (s) => s.add(item));
export const queueRemove = (id: number) => run("readwrite", (s) => s.delete(id));
