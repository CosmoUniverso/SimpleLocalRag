package main

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

type asset struct {
	Name string
	Size int64
	SHA  string
}

const candidateLabel = "SimpleLocalRAG v0.9.2-dev"

// The builder generates immutable pins from the checked candidate archives.
// A source-only build refuses to install until those pins exist.
var assets []asset
var exeSHA, manifestSHA string
var baseURL string              // Generated alongside the verified release pins.
var expandedArchiveBytes uint64 // Verified build-time uncompressed archive total.

type update struct {
	Text    string
	Percent int
}
type reporter func(string, int)

func hashFile(ctx context.Context, p string) (string, error) {
	f, e := os.Open(p)
	if e != nil {
		return "", e
	}
	defer f.Close()
	h := sha256.New()
	_, e = io.Copy(h, ctxReader{ctx, f})
	return hex.EncodeToString(h.Sum(nil)), e
}

type ctxReader struct {
	ctx context.Context
	r   io.Reader
}

func (r ctxReader) Read(b []byte) (int, error) {
	if e := r.ctx.Err(); e != nil {
		return 0, e
	}
	return r.r.Read(b)
}
func sizeOf(p string) int64 {
	s, e := os.Stat(p)
	if e != nil {
		return -1
	}
	return s.Size()
}
func download(ctx context.Context, client *http.Client, url string, a asset, cache string, progress func(int64)) (string, error) {
	dest := filepath.Join(cache, a.Name)
	part := dest + ".part"
	if sizeOf(dest) == a.Size {
		h, e := hashFile(ctx, dest)
		if e != nil {
			return "", e
		}
		if h == a.SHA {
			progress(a.Size)
			return dest, nil
		}
	}
	if e := os.Remove(dest); e != nil && !os.IsNotExist(e) {
		return "", e
	}
	n := sizeOf(part)
	if n < 0 {
		n = 0
	}
	if n > a.Size {
		if e := os.Remove(part); e != nil {
			return "", e
		}
		n = 0
	}
	if n < a.Size {
		req, e := http.NewRequestWithContext(ctx, "GET", url, nil)
		if e != nil {
			return "", e
		}
		req.Header.Set("Accept-Encoding", "identity")
		if n > 0 {
			req.Header.Set("Range", fmt.Sprintf("bytes=%d-", n))
		}
		resp, e := client.Do(req)
		if e != nil {
			return "", e
		}
		defer resp.Body.Close()
		flags := os.O_CREATE | os.O_WRONLY
		if resp.StatusCode == http.StatusPartialContent && n > 0 {
			want := fmt.Sprintf("bytes %d-%d/%d", n, a.Size-1, a.Size)
			if resp.Header.Get("Content-Range") != want {
				return "", fmt.Errorf("invalid Content-Range for %s", a.Name)
			}
			flags |= os.O_APPEND
		} else if resp.StatusCode == http.StatusOK {
			n = 0
			flags |= os.O_TRUNC
		} else {
			return "", fmt.Errorf("GitHub HTTP %d for %s", resp.StatusCode, a.Name)
		}
		f, e := os.OpenFile(part, flags, 0600)
		if e != nil {
			return "", e
		}
		progress(n)
		buf := make([]byte, 256*1024)
		last := time.Time{}
		for {
			nr, er := resp.Body.Read(buf)
			if nr > 0 {
				if int64(nr) > a.Size-n {
					f.Close()
					os.Remove(part)
					return "", fmt.Errorf("download exceeds expected size")
				}
				nw, ew := f.Write(buf[:nr])
				n += int64(nw)
				if ew != nil || nw != nr {
					f.Close()
					if ew != nil {
						return "", ew
					}
					return "", io.ErrShortWrite
				}
				if time.Since(last) > 200*time.Millisecond {
					progress(n)
					last = time.Now()
				}
			}
			if er != nil {
				if er != io.EOF {
					f.Close()
					return "", er
				}
				break
			}
			if e = ctx.Err(); e != nil {
				f.Close()
				return "", e
			}
		}
		if e = f.Close(); e != nil {
			return "", e
		}
	}
	if sizeOf(part) != a.Size {
		return "", fmt.Errorf("incomplete download: %s; reopen Setup to resume", a.Name)
	}
	h, e := hashFile(ctx, part)
	if e != nil {
		return "", e
	}
	if h != a.SHA {
		os.Remove(part)
		return "", fmt.Errorf("SHA-256 mismatch: %s; retry download", a.Name)
	}
	if e = os.Rename(part, dest); e != nil {
		return "", e
	}
	progress(a.Size)
	return dest, nil
}
func safeName(name string) (string, error) {
	// Candidate archives contain ordinary files under this exact root.
	if strings.ContainsAny(name, "\\:\x00") || !strings.HasPrefix(name, "SimpleLocalRAG/") {
		return "", fmt.Errorf("unsafe ZIP path: %q", name)
	}
	rel := strings.TrimPrefix(name, "SimpleLocalRAG/")
	if rel == "" {
		return "", fmt.Errorf("empty ZIP path")
	}
	for _, s := range strings.Split(rel, "/") {
		if s == "" || s == "." || s == ".." || strings.TrimRight(s, " .") != s || strings.ContainsAny(s, "<>\"|?*") {
			return "", fmt.Errorf("unsafe ZIP component: %q", s)
		}
		for _, r := range s {
			if r < 32 {
				return "", fmt.Errorf("control character in ZIP path")
			}
		}
		base := strings.ToUpper(strings.SplitN(s, ".", 2)[0])
		switch base {
		case "CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$":
			return "", fmt.Errorf("reserved Windows path")
		}
		if len(base) == 4 && (strings.HasPrefix(base, "COM") || strings.HasPrefix(base, "LPT")) && base[3] >= '0' && base[3] <= '9' {
			return "", fmt.Errorf("reserved Windows path")
		}
	}
	return filepath.FromSlash(rel), nil
}
func extract(ctx context.Context, archives []string, stage string, report reporter) error {
	var total uint64
	seen := map[string]bool{}
	for _, p := range archives {
		z, e := zip.OpenReader(p)
		if e != nil {
			return e
		}
		for _, f := range z.File {
			rel, e := safeName(f.Name)
			if e != nil {
				z.Close()
				return e
			}
			k := strings.ToLower(rel)
			if seen[k] || !f.Mode().IsRegular() {
				z.Close()
				return fmt.Errorf("duplicate or non-regular ZIP entry: %s", f.Name)
			}
			seen[k] = true
			if f.UncompressedSize64 > 2_000_000_000 || total > 16_000_000_000-f.UncompressedSize64 {
				z.Close()
				return fmt.Errorf("unexpected expanded size")
			}
			total += f.UncompressedSize64
		}
		z.Close()
	}
	var done uint64
	last := time.Time{}
	for i, p := range archives {
		z, e := zip.OpenReader(p)
		if e != nil {
			return e
		}
		for _, f := range z.File {
			if e = ctx.Err(); e != nil {
				z.Close()
				return e
			}
			rel, _ := safeName(f.Name)
			dest := filepath.Join(stage, rel)
			if e = os.MkdirAll(filepath.Dir(dest), 0700); e != nil {
				z.Close()
				return e
			}
			r, e := f.Open()
			if e != nil {
				z.Close()
				return e
			}
			w, e := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
			if e != nil {
				r.Close()
				z.Close()
				return e
			}
			n, e := io.Copy(w, ctxReader{ctx, r})
			ce := w.Close()
			r.Close()
			if e != nil || ce != nil || uint64(n) != f.UncompressedSize64 {
				z.Close()
				if e != nil {
					return e
				}
				if ce != nil {
					return ce
				}
				return fmt.Errorf("incomplete ZIP entry")
			}
			done += uint64(n)
			if time.Since(last) > 200*time.Millisecond {
				percent := 80
				if total > 0 {
					percent += int(done * 18 / total)
				}
				report(fmt.Sprintf("Extracting part %d/%d...", i+1, len(archives)), percent)
				last = time.Now()
			}
		}
		z.Close()
	}
	return nil
}
func pinnedDownloadClient() *http.Client {
	transport := http.DefaultTransport.(*http.Transport).Clone()
	transport.ResponseHeaderTimeout = 45 * time.Second
	transport.TLSHandshakeTimeout = 20 * time.Second
	transport.DisableKeepAlives = true
	return &http.Client{Transport: transport, CheckRedirect: func(req *http.Request, via []*http.Request) error {
		if len(via) > 10 || req.URL.Scheme != "https" {
			return fmt.Errorf("invalid redirect")
		}
		return nil
	}}
}

func install(ctx context.Context, root, cache, source string, report reporter) error {
	return installWithSpace(ctx, root, cache, source, report, nil)
}
func installWithSpace(ctx context.Context, root, cache, source string, report reporter, check func() error) error {
	if check != nil {
		if e := check(); e != nil {
			return e
		}
	}
	if _, e := os.Lstat(root); !os.IsNotExist(e) {
		return fmt.Errorf("installation folder already exists; no files overwritten")
	}
	if e := os.MkdirAll(cache, 0700); e != nil {
		return e
	}
	if e := os.MkdirAll(filepath.Dir(root), 0700); e != nil {
		return e
	}
	lock := filepath.Join(cache, "install.lock")
	lf, e := os.OpenFile(lock, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if e != nil {
		return fmt.Errorf("another setup is running, or install.lock remains after a crash: %s", lock)
	}
	lf.Close()
	defer os.Remove(lock)
	if len(assets) == 0 || exeSHA == "" || manifestSHA == "" {
		return fmt.Errorf("setup is missing verified candidate asset pins")
	}
	paths := make([]string, 0, len(assets))
	for i, a := range assets {
		report(fmt.Sprintf("Checking archive %d of %d...", i+1, len(assets)), i*80/len(assets))
		p := filepath.Join(source, a.Name)
		info, e := os.Lstat(p)
		if os.IsNotExist(e) && baseURL != "" {
			p, e = download(ctx, pinnedDownloadClient(), baseURL+a.Name, a, cache, func(n int64) {
				if a.Size > 0 {
					report(fmt.Sprintf("Downloading archive %d of %d (%.1f%%)...", i+1, len(assets), 100*float64(n)/float64(a.Size)), int((float64(i)+float64(n)/float64(a.Size))*80/float64(len(assets))))
				}
			})
			if e != nil {
				return e
			}
			paths = append(paths, p)
			continue
		}
		if e != nil || !info.Mode().IsRegular() || info.Size() != a.Size {
			return fmt.Errorf("missing or incomplete archive: %s", a.Name)
		}
		hash, e := hashFile(ctx, p)
		if e != nil {
			return e
		}
		if hash != a.SHA {
			return fmt.Errorf("SHA-256 mismatch: %s", a.Name)
		}
		paths = append(paths, p)
	}
	if check != nil {
		if e := check(); e != nil {
			return e
		}
	}
	stage, e := os.MkdirTemp(filepath.Dir(root), ".slr-cpu-p0-stage-")
	if e != nil {
		return e
	}
	defer os.RemoveAll(stage)
	report("Extracting verified archives...", 80)
	if e = extract(ctx, paths, stage, report); e != nil {
		return e
	}
	if e = prepareSupplier(ctx, source, cache, stage, report); e != nil {
		return e
	}
	report("Checking pinned executable and manifest...", 98)
	for p, want := range map[string]string{"SimpleLocalRAG.exe": exeSHA, "PORTABLE_MANIFEST.sha256": manifestSHA} {
		h, e := hashFile(ctx, filepath.Join(stage, p))
		if e != nil {
			return e
		}
		if h != want {
			return fmt.Errorf("candidate hash mismatch: %s", p)
		}
	}
	if e = ctx.Err(); e != nil {
		return e
	}
	if _, e = os.Lstat(root); !os.IsNotExist(e) {
		return fmt.Errorf("installation destination already exists")
	}
	if e = publishStage(stage, root); e != nil {
		return e
	}
	report("Installation complete.", 100)
	return nil
}
