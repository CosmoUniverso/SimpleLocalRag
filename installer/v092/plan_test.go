package main

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func withPins(t *testing.T) {
	oldAssets, oldWheel, oldFiles, oldExpanded := assets, supplierWheel, supplierFiles, expandedArchiveBytes
	t.Cleanup(func() {
		assets, supplierWheel, supplierFiles, expandedArchiveBytes = oldAssets, oldWheel, oldFiles, oldExpanded
	})
	assets = []asset{{"a.zip", 1000, "hash"}}
	supplierWheel = asset{"a.whl", 2000, "hash"}
	supplierFiles = []vendorFile{{"a", "b", "hash", 300}}
	expandedArchiveBytes = 4000
}
func TestChoiceCLI(t *testing.T) {
	p := filepath.Join(t.TempDir(), "new portable")
	c, ok, e := parseChoice([]string{"--portable", p})
	if e != nil || !ok || !c.Portable || c.Root != p {
		t.Fatal(c, ok, e)
	}
	if _, ok, e := parseChoice(nil); e != nil || ok {
		t.Fatal(ok, e)
	}
	for _, a := range [][]string{{"--portable"}, {"--portable", "relative"}, {"--bad", p}, {"--portable", p, "extra"}} {
		if _, _, e := parseChoice(a); e == nil {
			t.Fatal(a)
		}
	}
}
func TestDestinationNoOverwriteOrCacheOverlap(t *testing.T) {
	base := t.TempDir()
	cache := filepath.Join(base, "cache")
	root := filepath.Join(base, "new")
	if e := validateDestination(root, cache); e != nil {
		t.Fatal(e)
	}
	for _, p := range []string{base, cache, filepath.Join(cache, "new"), "relative"} {
		if e := validateDestination(p, cache); e == nil {
			t.Fatal(p)
		}
	}
	if e := os.Mkdir(root, 0700); e != nil {
		t.Fatal(e)
	}
	if e := validateDestination(root, cache); e == nil {
		t.Fatal("existing dir accepted")
	}
}
func TestExistingAncestorAndNonDirectory(t *testing.T) {
	base := t.TempDir()
	p, e := existingDirectory(filepath.Join(base, "x", "y"))
	if e != nil {
		t.Fatal(e)
	}
	want, _ := filepath.EvalSymlinks(base)
	if p != want {
		t.Fatal(p, want)
	}
	f := filepath.Join(base, "file")
	os.WriteFile(f, []byte("x"), 0600)
	if _, e := existingDirectory(filepath.Join(f, "y")); e == nil {
		t.Fatal("file accepted")
	}
}
func TestVolumeAccountingSameAndDifferent(t *testing.T) {
	withPins(t)
	base := t.TempDir()
	root := filepath.Join(base, "app")
	cache := filepath.Join(base, "cache")
	source := base
	needs, e := planSpace(root, cache, source, func(p string) (volumeInfo, error) { return volumeInfo{"C", "C:", 99_000_000_000}, nil })
	if e != nil || len(needs) != 1 || needs[0].Cache != 3000 || needs[0].Install != 4300 || needs[0].Model != modelBytes {
		t.Fatal(needs, e)
	}
	needs, e = planSpace(root, cache, source, func(p string) (volumeInfo, error) {
		if p == cache {
			return volumeInfo{"C", "C:", spaceMargin + 2999}, nil
		}
		return volumeInfo{"D", "D:", 99_000_000_000}, nil
	})
	if e != nil || len(needs) != 2 || needs[0].Install != 0 || needs[1].Cache != 0 {
		t.Fatal(needs, e)
	}
	if _, e = checkSpace(needs); e == nil {
		t.Fatal("cache shortage accepted")
	}
	needs[0].Volume.Free = 99_000_000_000
	needs[1].Volume.Free = needs[1].required() - 1
	if _, e = checkSpace(needs); e == nil {
		t.Fatal("destination shortage accepted")
	}
	needs[1].Volume.Free++
	if _, e = checkSpace(needs); e != nil {
		t.Fatal(e)
	}
}
func TestResumeAndLocalAssetsSpaceCredit(t *testing.T) {
	withPins(t)
	base := t.TempDir()
	cache := filepath.Join(base, "cache")
	os.Mkdir(cache, 0700)
	os.WriteFile(filepath.Join(cache, "a.zip.part"), make([]byte, 250), 0600)
	os.WriteFile(filepath.Join(base, "a.whl"), make([]byte, 2000), 0600)
	needs, e := planSpace(filepath.Join(base, "new"), cache, base, func(p string) (volumeInfo, error) { return volumeInfo{"same", "same", 99_000_000_000}, nil })
	if e != nil || needs[0].Cache != 750 {
		t.Fatal(needs, e)
	}
}
func TestSpaceProbeFailureClosed(t *testing.T) {
	withPins(t)
	if _, e := planSpace("root", "cache", t.TempDir(), func(string) (volumeInfo, error) { return volumeInfo{}, errors.New("probe failed") }); e == nil {
		t.Fatal("unknown disk accepted")
	}
}
func TestShortcutMessages(t *testing.T) {
	if n := shortcutNote(true, nil, nil); !strings.Contains(n, "no Desktop or Start menu") || strings.Contains(n, "shortcut created.") {
		t.Fatal(n)
	}
	n := shortcutNote(false, errors.New("existing"), nil)
	if !strings.Contains(n, "Desktop shortcut not created") || !strings.Contains(n, "Start menu shortcut created") {
		t.Fatal(n)
	}
}
func TestPublishRefusesExistingDestination(t *testing.T) {
	base := t.TempDir()
	stage := filepath.Join(base, "stage")
	root := filepath.Join(base, "root")
	os.Mkdir(stage, 0700)
	os.Mkdir(root, 0700)
	if e := publishStage(stage, root); e == nil {
		t.Fatal("existing target overwritten")
	}
	if _, e := os.Stat(stage); e != nil {
		t.Fatal(e)
	}
}
