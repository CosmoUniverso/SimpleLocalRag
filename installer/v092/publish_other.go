//go:build !windows

package main

import (
	"fmt"
	"os"
)

// Test-only on non-Windows: the executable installer is Windows-only.
func publishStage(stage, root string) error {
	if _, e := os.Lstat(root); !os.IsNotExist(e) {
		return fmt.Errorf("destination exists")
	}
	return os.Rename(stage, root)
}
