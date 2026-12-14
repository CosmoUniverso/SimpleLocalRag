//go:build windows

package main

import (
	"fmt"
	"runtime"
	"syscall"
	"unsafe"
)

// No MOVEFILE_REPLACE_EXISTING: an intervening destination is never replaced.
func publishStage(stage, root string) error {
	a, e := syscall.UTF16PtrFromString(stage)
	if e != nil {
		return e
	}
	b, e := syscall.UTF16PtrFromString(root)
	if e != nil {
		return e
	}
	r, _, err := kernel32.NewProc("MoveFileW").Call(uintptr(unsafe.Pointer(a)), uintptr(unsafe.Pointer(b)))
	runtime.KeepAlive(a)
	runtime.KeepAlive(b)
	if r == 0 {
		return fmt.Errorf("publish without overwrite: %w", err)
	}
	return nil
}
