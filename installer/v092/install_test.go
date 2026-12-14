package main

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func fixtureAsset(data string) asset {
	return asset{"test.zip", int64(len(data)), fmt.Sprintf("%x", sha256.Sum256([]byte(data)))}
}
func TestDownloadResume(t *testing.T) {
	data := "1234567890abcdef"
	a := fixtureAsset(data)
	d := t.TempDir()
	os.WriteFile(filepath.Join(d, a.Name+".part"), []byte(data[:5]), 0600)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Header.Get("Range") != "bytes=5-" {
			t.Error("range missing")
		}
		w.Header().Set("Content-Range", fmt.Sprintf("bytes 5-%d/%d", len(data)-1, len(data)))
		w.WriteHeader(206)
		fmt.Fprint(w, data[5:])
	}))
	defer s.Close()
	p, e := download(context.Background(), s.Client(), s.URL, a, d, func(int64) {})
	if e != nil {
		t.Fatal(e)
	}
	b, _ := os.ReadFile(p)
	if string(b) != data {
		t.Fatal("wrong data")
	}
}
func TestDownloadRangeIgnored(t *testing.T) {
	data := "1234567890"
	a := fixtureAsset(data)
	d := t.TempDir()
	os.WriteFile(filepath.Join(d, a.Name+".part"), []byte("123"), 0600)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, data) }))
	defer s.Close()
	p, e := download(context.Background(), s.Client(), s.URL, a, d, func(int64) {})
	if e != nil {
		t.Fatal(e)
	}
	b, _ := os.ReadFile(p)
	if string(b) != data {
		t.Fatal("wrong data")
	}
}
func TestWrongHash(t *testing.T) {
	a := fixtureAsset("right")
	d := t.TempDir()
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { fmt.Fprint(w, "wrong") }))
	defer s.Close()
	_, e := download(context.Background(), s.Client(), s.URL, a, d, func(int64) {})
	if e == nil || !strings.Contains(e.Error(), "SHA-256") {
		t.Fatal(e)
	}
	if _, e = os.Stat(filepath.Join(d, a.Name+".part")); !os.IsNotExist(e) {
		t.Fatal("bad file kept")
	}
}
func TestWrongRange(t *testing.T) {
	a := fixtureAsset("right")
	d := t.TempDir()
	os.WriteFile(filepath.Join(d, a.Name+".part"), []byte("ri"), 0600)
	s := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Range", "bytes 1-4/5")
		w.WriteHeader(206)
		fmt.Fprint(w, "ight")
	}))
	defer s.Close()
	if _, e := download(context.Background(), s.Client(), s.URL, a, d, func(int64) {}); e == nil {
		t.Fatal("bad range accepted")
	}
}
func TestCached(t *testing.T) {
	a := fixtureAsset("right")
	d := t.TempDir()
	p := filepath.Join(d, a.Name)
	os.WriteFile(p, []byte("right"), 0600)
	if got, e := download(context.Background(), nil, "", a, d, func(int64) {}); e != nil || got != p {
		t.Fatal(got, e)
	}
}
func archive(t *testing.T, files map[string]string) string {
	t.Helper()
	p := filepath.Join(t.TempDir(), "a.zip")
	f, e := os.Create(p)
	if e != nil {
		t.Fatal(e)
	}
	z := zip.NewWriter(f)
	for k, v := range files {
		w, e := z.Create(k)
		if e != nil {
			t.Fatal(e)
		}
		fmt.Fprint(w, v)
	}
	if e = z.Close(); e != nil {
		t.Fatal(e)
	}
	f.Close()
	return p
}
func TestExtract(t *testing.T) {
	d := t.TempDir()
	a := archive(t, map[string]string{"SimpleLocalRAG/a/file.txt": "ok"})
	b := archive(t, map[string]string{"SimpleLocalRAG/other.txt": "more"})
	if e := extract(context.Background(), []string{a, b}, d, func(string, int) {}); e != nil {
		t.Fatal(e)
	}
	v, e := os.ReadFile(filepath.Join(d, "a", "file.txt"))
	if e != nil || string(v) != "ok" {
		t.Fatal(e)
	}
}
func TestRejectTraversal(t *testing.T) {
	for _, p := range []string{"SimpleLocalRAG/../x", "SimpleLocalRAG/a\\x", "SimpleLocalRAG/a:stream", "SimpleLocalRAG/CON.txt", "SimpleLocalRAG/a. /x", "/SimpleLocalRAG/x", "SimpleLocalRAG/a//x"} {
		if _, e := safeName(p); e == nil {
			t.Errorf("accepted %s", p)
		}
	}
}
func TestRejectDuplicate(t *testing.T) {
	a := archive(t, map[string]string{"SimpleLocalRAG/A.txt": "one"})
	b := archive(t, map[string]string{"SimpleLocalRAG/a.txt": "two"})
	if e := extract(context.Background(), []string{a, b}, t.TempDir(), func(string, int) {}); e == nil {
		t.Fatal("duplicate accepted")
	}
}
func TestCancel(t *testing.T) {
	ctx, cancel := context.WithCancel(context.Background())
	cancel()
	a := archive(t, map[string]string{"SimpleLocalRAG/a.txt": "one"})
	if e := extract(ctx, []string{a}, t.TempDir(), func(string, int) {}); e == nil {
		t.Fatal("cancellation ignored")
	}
}
func TestNoOverwrite(t *testing.T) {
	d := t.TempDir()
	if e := install(context.Background(), d, filepath.Join(d, "cache"), t.TempDir(), func(string, int) {}); e == nil {
		t.Fatal("overwrite accepted")
	}
}

func TestCandidateInstallChecksLocalPinsAndPreservesArchives(t *testing.T) {
	source := t.TempDir()
	workspace := t.TempDir()
	root := filepath.Join(workspace, "Programs", "SimpleLocalRAG-CPU-P0")
	cache := filepath.Join(workspace, "cache")
	exe, manifest := "fixture executable", "fixture manifest"
	archivePath := archive(t, map[string]string{
		"SimpleLocalRAG/SimpleLocalRAG.exe":                     exe,
		"SimpleLocalRAG/PORTABLE_MANIFEST.sha256":               manifest,
		"SimpleLocalRAG/models/bonsai/bin/cpu/llama-server.exe": "fixture cpu runtime",
	})
	data, err := os.ReadFile(archivePath)
	if err != nil {
		t.Fatal(err)
	}
	oldAssets, oldExe, oldManifest := assets, exeSHA, manifestSHA
	t.Cleanup(func() { assets, exeSHA, manifestSHA = oldAssets, oldExe, oldManifest })
	zipAsset := fixtureAsset(string(data))
	assets = []asset{zipAsset}
	exeSHA, manifestSHA = fixtureAsset(exe).SHA, fixtureAsset(manifest).SHA
	localArchive := filepath.Join(source, zipAsset.Name)
	bad := append([]byte(nil), data...)
	bad[0] ^= 0xff
	if err := os.WriteFile(localArchive, bad, 0600); err != nil {
		t.Fatal(err)
	}
	if err := install(context.Background(), root, cache, source, func(string, int) {}); err == nil {
		t.Fatal("mismatched candidate accepted")
	}
	if _, err := os.Stat(root); !os.IsNotExist(err) {
		t.Fatal("failed installation exposed a destination")
	}
	if err := os.WriteFile(localArchive, data, 0600); err != nil {
		t.Fatal(err)
	}
	if err := install(context.Background(), root, cache, source, func(string, int) {}); err != nil {
		t.Fatal(err)
	}
	if binary, err := os.ReadFile(filepath.Join(root, "SimpleLocalRAG.exe")); err != nil || string(binary) != exe {
		t.Fatal("candidate executable missing or different", err)
	}
	if _, err := os.Stat(localArchive); err != nil {
		t.Fatal("source archive removed", err)
	}
}

func TestAutomaticInstallDownloadsMissingArchive(t *testing.T) {
	exe, manifest := "fixture app", "fixture manifest"
	path := archive(t, map[string]string{"SimpleLocalRAG/SimpleLocalRAG.exe": exe, "SimpleLocalRAG/PORTABLE_MANIFEST.sha256": manifest})
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	a := fixtureAsset(string(data))
	oldAssets, oldExe, oldManifest, oldURL := assets, exeSHA, manifestSHA, baseURL
	t.Cleanup(func() { assets, exeSHA, manifestSHA, baseURL = oldAssets, oldExe, oldManifest, oldURL })
	assets, exeSHA, manifestSHA = []asset{a}, fixtureAsset(exe).SHA, fixtureAsset(manifest).SHA
	hits := 0
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		hits++
		if r.URL.Path != "/"+a.Name {
			t.Error("wrong URL")
		}
		w.Write(data)
	}))
	defer server.Close()
	baseURL = server.URL + "/"
	d := t.TempDir()
	dest := filepath.Join(d, "app")
	if err := install(context.Background(), dest, filepath.Join(d, "cache"), t.TempDir(), func(string, int) {}); err != nil {
		t.Fatal(err)
	}
	if hits != 1 {
		t.Fatal("download not used")
	}
	got, err := os.ReadFile(filepath.Join(dest, "SimpleLocalRAG.exe"))
	if err != nil || string(got) != exe {
		t.Fatal("incorrect executable", err)
	}
}
