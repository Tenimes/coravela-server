// ctx.api: the app's JSON API (src/app/server.py). Paths are under /api, given with or without that prefix.
// get() parses JSON and throws ApiError (status, body; `missing` when a result is not computed yet). Results and
// regions do not change between two computations, so their GETs are kept for the session; invalidate() drops them
// (the demos view does after a recompute).

export class ApiError extends Error {
  constructor(status, body, path) {
    super((body && body.error) || `${status} on ${path}`);
    this.status = status;
    this.body = body;
    this.path = path;
    this.missing = !!(body && body.missing) || status === 404;
  }
}

const KEEP = /^\/(teams\/[^/]+\/results\/|regions\/)/;

export function createApi(base = '/api') {
  const kept = new Map();
  const norm = (path) => (path.startsWith(base + '/') ? path.slice(base.length) : path.startsWith('/') ? path : `/${path}`);
  const url = (path) => base + norm(path);

  async function request(method, path, body, opts = {}) {
    const init = { method, signal: opts.signal, headers: { Accept: 'application/json' } };
    if (body instanceof FormData) init.body = body;
    else if (body !== undefined) {
      init.body = JSON.stringify(body);
      init.headers['Content-Type'] = 'application/json';
    }
    const res = await fetch(url(path), init);
    const text = await res.text();
    let data = null;
    try { data = text ? JSON.parse(text) : null; } catch { data = text; }
    if (res.status === 401 && data && data.login) location.replace('/login');   // the session ended: log in again
    if (!res.ok) throw new ApiError(res.status, data, norm(path));
    return data;
  }

  return {
    url,
    get(path, { fresh = false, signal } = {}) {
      const p = norm(path);
      if (!KEEP.test(p)) return request('GET', p, undefined, { signal });
      if (fresh || !kept.has(p)) {
        const pending = request('GET', p);
        kept.set(p, pending);
        pending.catch(() => kept.delete(p));
      }
      return kept.get(p);
    },
    post: (path, body, opts) => request('POST', path, body, opts),
    put: (path, body, opts) => request('PUT', path, body, opts),
    del: (path, opts) => request('DELETE', path, undefined, opts),
    /** POST a FormData (demos), reporting upload progress 0..1; resolves to the parsed answer. */
    upload(path, form, onProgress) {
      return new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', url(path));
        xhr.setRequestHeader('Accept', 'application/json');
        xhr.upload.onprogress = (e) => { if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total); };
        xhr.onload = () => {
          let data = null;
          try { data = xhr.responseText ? JSON.parse(xhr.responseText) : null; } catch { data = xhr.responseText; }
          if (xhr.status >= 200 && xhr.status < 300) resolve(data); else reject(new ApiError(xhr.status, data, norm(path)));
        };
        xhr.onerror = () => reject(new ApiError(0, { error: 'the app is not answering (is the server running?)' }, norm(path)));
        xhr.send(form);
      });
    },
    /** forget kept answers under a prefix (all of them by default) */
    invalidate(prefix = '') {
      const p = prefix ? norm(prefix) : '';
      for (const key of [...kept.keys()]) if (key.startsWith(p)) kept.delete(key);
    },
  };
}
