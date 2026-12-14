package main

import (
	"archive/zip"
	"context"
	"crypto/sha256"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

func TestSupplierMaterialization(t *testing.T) {
	for _, kind := range []string{"ok", "bad-hash", "duplicate", "missing", "overwrite", "traversal"} {
		t.Run(kind, func(t *testing.T) {
			d := t.TempDir()
			w := filepath.Join(d, "test.whl")
			f, e := os.Create(w)
			if e != nil {
				t.Fatal(e)
			}
			z := zip.NewWriter(f)
			data := []byte("fixture")
			m := "torch/lib/fixture.dll"
			dest := "_internal/" + m
			sha := fmt.Sprintf("%x", sha256.Sum256(data))
			if kind != "missing" {
				a, _ := z.Create(m)
				a.Write(data)
			}
			if kind == "duplicate" {
				a, _ := z.Create(m)
				a.Write(data)
			}
			if e = z.Close(); e != nil {
				t.Fatal(e)
			}
			f.Close()
			stage := filepath.Join(d, "stage")
			os.MkdirAll(stage, 0700)
			if kind == "overwrite" {
				p := filepath.Join(stage, filepath.FromSlash(dest))
				os.MkdirAll(filepath.Dir(p), 0700)
				os.WriteFile(p, []byte("original"), 0600)
			}
			if kind == "traversal" {
				m = "torch/lib/../fixture.dll"
				dest = "_internal/" + m
			}
			if kind == "bad-hash" {
				sha = fmt.Sprintf("%064d", 0)
			}
			e = materializeSupplier(context.Background(), w, stage, []vendorFile{{m, dest, sha, int64(len(data))}})
			if kind == "ok" {
				if e != nil {
					t.Fatal(e)
				}
				b, e := os.ReadFile(filepath.Join(stage, filepath.FromSlash(dest)))
				if e != nil || string(b) != string(data) {
					t.Fatal("wrong data")
				}
			} else {
				if e == nil {
					t.Fatal("invalid fixture accepted")
				}
				if kind == "overwrite" {
					b, _ := os.ReadFile(filepath.Join(stage, filepath.FromSlash(dest)))
					if string(b) != "original" {
						t.Fatal("overwrote")
					}
				}
			}
		})
	}
}
