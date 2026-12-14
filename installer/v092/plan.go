package main

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

const modelBytes uint64 = 6232818944         // pinned Bonsai GGUF; first app launch, not Setup
const spaceMargin uint64 = 512 * 1024 * 1024 // filesystem/temporary metadata headroom per volume

type setupChoice struct {
	Portable bool
	Root     string
}

func parseChoice(args []string) (setupChoice, bool, error) {
	if len(args) == 0 {
		return setupChoice{}, false, nil
	}
	if len(args) != 2 || args[0] != "--portable" || !filepath.IsAbs(args[1]) {
		return setupChoice{}, false, fmt.Errorf("Usage: Setup.exe --portable <new absolute directory>")
	}
	return setupChoice{true, filepath.Clean(args[1])}, true, nil
}
func validateDestination(root, cache string) error {
	if !filepath.IsAbs(root) || !filepath.IsAbs(cache) || filepath.Dir(root) == root {
		return fmt.Errorf("select a new absolute installation directory, not a volume root")
	}
	if _, err := os.Lstat(root); !os.IsNotExist(err) {
		return fmt.Errorf("installation destination already exists or is inaccessible; no overwrite")
	}
	// Resolve existing ancestors before comparing paths to catch aliases/junctions.
	r, err := resolvedPath(root)
	if err != nil {
		return err
	}
	c, err := resolvedPath(cache)
	if err != nil {
		return err
	}
	for _, pair := range [][2]string{{r, c}, {c, r}} {
		// Windows paths are case insensitive. This conservative comparison is also safe on Linux fixtures.
		a, b := strings.ToLower(pair[0]), strings.ToLower(pair[1])
		rel, e := filepath.Rel(a, b)
		if e == nil && rel != ".." && !strings.HasPrefix(rel, ".."+string(os.PathSeparator)) {
			return fmt.Errorf("destination and download cache must not overlap")
		}
	}
	return nil
}
func existingDirectory(path string) (string, error) {
	p := filepath.Clean(path)
	for {
		info, e := os.Stat(p)
		if e == nil {
			if !info.IsDir() {
				return "", fmt.Errorf("not a directory: %s", p)
			}
			return filepath.EvalSymlinks(p)
		}
		if !os.IsNotExist(e) {
			return "", e
		}
		parent := filepath.Dir(p)
		if parent == p {
			return "", e
		}
		p = parent
	}
}
func resolvedPath(path string) (string, error) {
	p := filepath.Clean(path)
	var tail []string
	for {
		info, e := os.Stat(p)
		if e == nil {
			if !info.IsDir() {
				return "", fmt.Errorf("not a directory: %s", p)
			}
			break
		}
		if !os.IsNotExist(e) {
			return "", e
		}
		parent := filepath.Dir(p)
		if parent == p {
			return "", e
		}
		tail = append(tail, filepath.Base(p))
		p = parent
	}
	resolved, e := filepath.EvalSymlinks(p)
	if e != nil {
		return "", e
	}
	for i := len(tail) - 1; i >= 0; i-- {
		resolved = filepath.Join(resolved, tail[i])
	}
	return resolved, nil
}

type volumeInfo struct {
	ID, Display string
	Free        uint64
}
type spaceNeed struct {
	Volume                volumeInfo
	Cache, Install, Model uint64
}

func (n spaceNeed) required() uint64 { return n.Cache + n.Install + n.Model + spaceMargin }

// All files already at the source are validated by the unchanged install path.
// A cache credit is based on regular file length; corrupt full files are removed before
// replacement, and an ignored range truncates the partial. No extra simultaneous copy.
func downloadNeed(a asset, source, cache string) uint64 {
	if a.Size <= 0 {
		return 0
	}
	if info, e := os.Lstat(filepath.Join(source, a.Name)); e == nil && info.Mode().IsRegular() && info.Size() == a.Size {
		return 0
	}
	var credit int64
	for _, suffix := range []string{"", ".part"} {
		if info, e := os.Lstat(filepath.Join(cache, a.Name+suffix)); e == nil && info.Mode().IsRegular() && info.Size() >= 0 && info.Size() <= a.Size && info.Size() > credit {
			credit = info.Size()
		}
	}
	return uint64(a.Size - credit)
}
func planSpace(root, cache, source string, lookup func(string) (volumeInfo, error)) ([]spaceNeed, error) {
	if expandedArchiveBytes == 0 || expandedArchiveBytes > 16_000_000_000 {
		return nil, fmt.Errorf("missing or invalid expanded archive pin")
	}
	var download uint64
	for _, a := range assets {
		if a.Size <= 0 || a.Size > 16_000_000_000 {
			return nil, fmt.Errorf("invalid archive size pin")
		}
		download += downloadNeed(a, source, cache)
	}
	var vendor uint64
	if len(supplierFiles) > 0 {
		if supplierWheel.Size <= 0 || supplierWheel.Size >= 10_000_000_000 {
			return nil, fmt.Errorf("invalid supplier wheel pin")
		}
		download += downloadNeed(supplierWheel, source, cache)
		for _, f := range supplierFiles {
			if f.Size <= 0 || f.Size > 2_000_000_000 {
				return nil, fmt.Errorf("invalid supplier size pin")
			}
			vendor += uint64(f.Size)
		}
	}
	cv, e := lookup(cache)
	if e != nil {
		return nil, e
	}
	rv, e := lookup(root)
	if e != nil {
		return nil, e
	}
	if cv.ID == "" || rv.ID == "" {
		return nil, fmt.Errorf("cannot identify disk volume")
	}
	install := expandedArchiveBytes + vendor
	if strings.EqualFold(cv.ID, rv.ID) {
		if cv.Free < rv.Free {
			rv.Free = cv.Free
		}
		return []spaceNeed{{rv, download, install, modelBytes}}, nil
	}
	return []spaceNeed{{cv, download, 0, 0}, {rv, 0, install, modelBytes}}, nil
}
func checkSpace(needs []spaceNeed) (string, error) {
	var lines []string
	var insufficient bool
	for _, n := range needs {
		lines = append(lines, fmt.Sprintf("%s: need %.2f GB (cache %.2f, app %.2f, model %.2f + margin), free %.2f GB", n.Volume.Display, float64(n.required())/1e9, float64(n.Cache)/1e9, float64(n.Install)/1e9, float64(n.Model)/1e9, float64(n.Volume.Free)/1e9))
		if n.Volume.Free < n.required() {
			insufficient = true
		}
	}
	text := strings.Join(lines, "\n")
	if insufficient {
		return text, fmt.Errorf("insufficient free disk space on at least one required volume")
	}
	return text, nil
}
func shortcutNote(portable bool, desktop, start error) string {
	if portable {
		return "Portable mode: no Desktop or Start menu shortcuts created."
	}
	status := func(name string, e error) string {
		if e == nil {
			return name + " shortcut created."
		}
		return name + " shortcut not created: " + e.Error()
	}
	return status("Desktop", desktop) + "\n" + status("Start menu", start)
}
