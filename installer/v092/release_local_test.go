package main

import (
	"bufio"
	"context"
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// Run once on the final Windows build with actual pins and local assets.
// This does not start the app, download models, or execute inference.
func TestReleaseLocalInstall(t *testing.T) {
	source := os.Getenv("SLR_RELEASE_TEST_SOURCE")
	if source == "" {
		t.Skip("real pinned release assets not provided")
	}
	if len(assets) == 0 || len(supplierFiles) != 35 {
		t.Fatal("real release pins required")
	}
	for _, a := range append(append([]asset{}, assets...), supplierWheel) {
		p := filepath.Join(source, a.Name)
		h, e := hashFile(context.Background(), p)
		if e != nil || h != a.SHA || sizeOf(p) != a.Size {
			t.Fatalf("missing or bad local asset: %s", a.Name)
		}
	}
	base := t.TempDir()
	root := filepath.Join(base, "portable")
	cache := filepath.Join(base, "cache")
	if e := install(context.Background(), root, cache, source, func(s string, p int) { t.Logf("%d%% %s", p, s) }); e != nil {
		t.Fatal(e)
	}
	mf, e := os.Open(filepath.Join(root, "PORTABLE_MANIFEST.sha256"))
	if e != nil {
		t.Fatal(e)
	}
	defer mf.Close()
	scan := bufio.NewScanner(mf)
	seen := map[string]bool{}
	for scan.Scan() {
		parts := strings.SplitN(scan.Text(), "  ", 2)
		if len(parts) != 2 || len(parts[0]) != 64 {
			t.Fatal("invalid manifest row")
		}
		rel, e := safeName("SimpleLocalRAG/" + parts[1])
		if e != nil {
			t.Fatal(e)
		}
		k := strings.ToLower(rel)
		if seen[k] {
			t.Fatal("duplicate manifest path")
		}
		seen[k] = true
		h, e := hashFile(context.Background(), filepath.Join(root, rel))
		if e != nil || h != parts[0] {
			t.Fatalf("installed manifest mismatch: %s", rel)
		}
	}
	if e = scan.Err(); e != nil {
		t.Fatal(e)
	}
	for _, f := range supplierFiles {
		if !seen[strings.ToLower(filepath.FromSlash(f.Destination))] {
			t.Fatalf("unsealed supplier file: %s", f.Destination)
		}
	}
	for _, n := range []string{"nvperf_host.dll", "cusolverMg64_11.dll"} {
		if _, e = os.Lstat(filepath.Join(root, "_internal", "torch", "lib", n)); !os.IsNotExist(e) {
			t.Fatalf("excluded file present: %s", n)
		}
	}
	h, e := hashFile(context.Background(), filepath.Join(root, "SimpleLocalRAG.exe"))
	if e != nil || h != exeSHA {
		t.Fatal("wrong app EXE")
	}
	fmt.Printf("LOCAL REAL INSTALL: PASS (%d sealed files, %d supplier DLLs, app SHA256 %s)\n", len(seen), len(supplierFiles), h)
}
