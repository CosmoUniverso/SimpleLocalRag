package main

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// A supplier wheel is fetched directly from the official provider. Only the
// exact native files pinned from the qualified 0294 package are extracted.
// This is setup/portable provisioning, not a change to the offline engine.
type vendorFile struct {
	Member, Destination, SHA string
	Size                     int64
}

var supplierWheel asset
var supplierURL string
var supplierFiles []vendorFile

func materializeSupplier(ctx context.Context, wheel, stage string, files []vendorFile) error {
	z, e := zip.OpenReader(wheel)
	if e != nil {
		return e
	}
	defer z.Close()
	wanted := map[string]vendorFile{}
	seen := map[string]bool{}
	found := map[string]*zip.File{}
	for _, f := range files {
		// Only DLLs in this one package directory. The destination is derived,
		// not controlled by an arbitrary archive entry or a remote manifest.
		if !strings.HasPrefix(f.Member, "torch/lib/") || strings.ContainsAny(strings.TrimPrefix(f.Member, "torch/lib/"), "/\\:\x00") || !strings.HasSuffix(strings.ToLower(f.Member), ".dll") || f.Destination != "_internal/"+f.Member || f.Size <= 0 || f.Size > 2_000_000_000 || len(f.SHA) != 64 {
			return fmt.Errorf("invalid supplier pin")
		}
		rel, e := safeName("SimpleLocalRAG/" + f.Destination)
		if e != nil {
			return e
		}
		k := strings.ToLower(rel)
		if seen[k] {
			return fmt.Errorf("duplicate supplier destination")
		}
		seen[k] = true
		wanted[f.Member] = f
		if _, e = os.Lstat(filepath.Join(stage, rel)); !os.IsNotExist(e) {
			return fmt.Errorf("supplier destination already exists: %s", rel)
		}
	}
	for _, i := range z.File {
		if f, ok := wanted[i.Name]; ok {
			if found[i.Name] != nil || !i.Mode().IsRegular() || i.UncompressedSize64 != uint64(f.Size) {
				return fmt.Errorf("invalid supplier member: %s", i.Name)
			}
			found[i.Name] = i
		}
	}
	if len(found) != len(wanted) {
		return fmt.Errorf("missing pinned supplier member")
	}
	for _, f := range files {
		if e = ctx.Err(); e != nil {
			return e
		}
		dest := filepath.Join(stage, filepath.FromSlash(f.Destination))
		if e = os.MkdirAll(filepath.Dir(dest), 0700); e != nil {
			return e
		}
		r, e := found[f.Member].Open()
		if e != nil {
			return e
		}
		w, e := os.OpenFile(dest, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
		if e != nil {
			r.Close()
			return e
		}
		h := sha256.New()
		n, e := io.Copy(io.MultiWriter(w, h), io.LimitReader(ctxReader{ctx, r}, f.Size+1))
		ce := w.Close()
		re := r.Close()
		if e != nil || ce != nil || re != nil || n != f.Size || hex.EncodeToString(h.Sum(nil)) != f.SHA {
			os.Remove(dest)
			return fmt.Errorf("supplier member verification failed: %s", f.Member)
		}
	}
	return nil
}

func prepareSupplier(ctx context.Context, source, cache, stage string, report reporter) error {
	if len(supplierFiles) == 0 {
		return nil
	}
	if supplierURL == "" || supplierWheel.Size <= 0 || len(supplierWheel.SHA) != 64 {
		return fmt.Errorf("missing official supplier pin")
	}
	path := filepath.Join(source, supplierWheel.Name)
	info, e := os.Lstat(path)
	if os.IsNotExist(e) {
		path, e = download(ctx, pinnedDownloadClient(), supplierURL, supplierWheel, cache, func(n int64) {
			report(fmt.Sprintf("Downloading official PyTorch runtime (%.1f%%)...", 100*float64(n)/float64(supplierWheel.Size)), 80+int(n*10/supplierWheel.Size))
		})
		if e != nil {
			return e
		}
	} else {
		if e != nil || !info.Mode().IsRegular() || info.Size() != supplierWheel.Size {
			return fmt.Errorf("invalid local supplier wheel")
		}
		h, e := hashFile(ctx, path)
		if e != nil || h != supplierWheel.SHA {
			return fmt.Errorf("local supplier wheel SHA-256 mismatch")
		}
	}
	report("Verifying and extracting official PyTorch runtime...", 90)
	return materializeSupplier(ctx, path, stage, supplierFiles)
}
