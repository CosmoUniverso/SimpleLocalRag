//go:build windows

package main

import (
	"fmt"
	"path/filepath"
	"runtime"
	"strings"
	"syscall"
	"unsafe"
)

var selecting bool
var selected setupChoice
var selectedOK bool
var standardButton, portableButton, destinationEdit uintptr
var standardPath, portablePath, selectionCache string
var pGetText = user32.NewProc("GetWindowTextW")
var shell32 = syscall.NewLazyDLL("shell32.dll")
var ole32 = syscall.NewLazyDLL("ole32.dll")

const (
	idStandard = 201
	idPortable = 202
	idBrowse   = 203
	idContinue = 204
	idAbort    = 205
)

func selectedPortable() bool { r, _, _ := pSend.Call(portableButton, 0x00F0, 0, 0); return r == 1 }
func windowText(h uintptr) string {
	b := make([]uint16, 32768)
	n, _, _ := pGetText.Call(h, uintptr(unsafe.Pointer(&b[0])), uintptr(len(b)))
	return syscall.UTF16ToString(b[:int(n)])
}
func modePath() string {
	if selectedPortable() {
		return portablePath
	}
	return standardPath
}

type browseInfo struct {
	Owner, Root        uintptr
	DisplayName, Title *uint16
	Flags              uint32
	Callback, Param    uintptr
	Image              int32
}

func browseParent(owner uintptr) (string, error) {
	// The native folder picker runs on the GUI's locked STA thread.
	hr, _, _ := ole32.NewProc("CoInitializeEx").Call(0, 2)
	if int32(hr) < 0 {
		return "", fmt.Errorf("folder dialog COM initialization failed (0x%x)", uint32(hr))
	}
	defer ole32.NewProc("CoUninitialize").Call()
	var display [260]uint16
	title, _ := syscall.UTF16PtrFromString("Select the parent folder for a NEW installation directory")
	const browseFolders = 0x0001
	const browseEditBox = 0x0010
	const browseNewDialog = 0x0040
	bi := browseInfo{Owner: owner, DisplayName: &display[0], Title: title, Flags: browseFolders | browseEditBox | browseNewDialog}
	pidl, _, _ := shell32.NewProc("SHBrowseForFolderW").Call(uintptr(unsafe.Pointer(&bi)))
	runtime.KeepAlive(&bi)
	if pidl == 0 {
		return "", nil
	}
	defer ole32.NewProc("CoTaskMemFree").Call(pidl)
	var buf [260]uint16
	ok, _, _ := shell32.NewProc("SHGetPathFromIDListW").Call(pidl, uintptr(unsafe.Pointer(&buf[0])))
	if ok == 0 {
		return "", fmt.Errorf("selected location is not a local filesystem folder")
	}
	return syscall.UTF16ToString(buf[:]), nil
}
func selectionProc(h uintptr, m uint32, wp, lp uintptr) uintptr {
	switch m {
	case 0x0111:
		switch wp & 0xffff {
		case idStandard, idPortable:
			setText(destinationEdit, modePath())
			return 0
		case idBrowse:
			folder, e := browseParent(h)
			if e != nil {
				msg(h, e.Error(), 0x10)
			} else if folder != "" {
				setText(destinationEdit, filepath.Join(folder, filepath.Base(modePath())))
			}
			return 0
		case idContinue:
			r := strings.TrimSpace(windowText(destinationEdit))
			if e := validateDestination(r, selectionCache); e != nil {
				msg(h, e.Error(), 0x10)
				return 0
			}
			selected = setupChoice{selectedPortable(), filepath.Clean(r)}
			selectedOK = true
			pDestroy.Call(h)
			return 0
		case idAbort:
			pDestroy.Call(h)
			return 0
		}
	case 0x0010:
		pDestroy.Call(h)
		return 0
	case 0x0002:
		pPostQuit.Call(0)
		return 0
	}
	r, _, _ := pDefWindow.Call(h, uintptr(m), wp, lp)
	return r
}
func chooseInstallation(instance uintptr, class *uint16, local, source, cache string) (setupChoice, bool) {
	selecting = true
	selectedOK = false
	selectionCache = cache
	standardPath = filepath.Join(local, "Programs", "SimpleLocalRAG-v0.9.2-dev")
	portablePath = filepath.Join(source, "SimpleLocalRAG-Portable-v0.9.2-dev")
	defer func() { selecting = false }()
	title, _ := syscall.UTF16PtrFromString("SimpleLocalRAG - Installation options")
	sw, _, _ := pGetMetrics.Call(0)
	sh, _, _ := pGetMetrics.Call(1)
	selectionWindow, _, _ := pCreate.Call(0, uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(title)), 0x00CA0000, (sw-640)/2, (sh-310)/2, 640, 310, 0, 0, instance, 0)
	runtime.KeepAlive(class)
	runtime.KeepAlive(title)
	if selectionWindow == 0 {
		msg(0, "Cannot create installation options window.", 0x10)
		return setupChoice{}, false
	}
	control(selectionWindow, "STATIC", "Choose installation type and destination", 0x50000000, 20, 14, 585, 24, 0)
	standardButton = control(selectionWindow, "BUTTON", "Standard - Desktop and Start menu shortcuts", 0x50030009, 20, 42, 585, 26, idStandard)
	portableButton = control(selectionWindow, "BUTTON", "Portable - no automatic shortcuts; copy folder only after closing the app", 0x50010009, 20, 76, 595, 26, idPortable)
	pSend.Call(standardButton, 0x00F1, 1, 0)
	control(selectionWindow, "STATIC", "New installation directory (Browse chooses its parent)", 0x50000000, 20, 116, 590, 22, 0)
	destinationEdit = control(selectionWindow, "EDIT", standardPath, 0x50810080, 20, 140, 485, 26, 0)
	control(selectionWindow, "BUTTON", "Browse...", 0x50010000, 515, 140, 95, 26, idBrowse)
	control(selectionWindow, "STATIC", "Download cache remains in LOCALAPPDATA. Existing folders are never overwritten.", 0x50000000, 20, 180, 590, 38, 0)
	control(selectionWindow, "BUTTON", "Cancel", 0x50010000, 400, 225, 95, 30, idAbort)
	control(selectionWindow, "BUTTON", "Next", 0x50010001, 510, 225, 100, 30, idContinue)
	pShow.Call(selectionWindow, 5)
	pUpdate.Call(selectionWindow)
	pSetFocus.Call(standardButton)
	var m message
	for {
		r, _, _ := pGetMessage.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(r) <= 0 {
			break
		}
		pTranslate.Call(uintptr(unsafe.Pointer(&m)))
		pDispatch.Call(uintptr(unsafe.Pointer(&m)))
	}
	return selected, selectedOK
}
func windowsVolume(path string) (volumeInfo, error) {
	existing, e := existingDirectory(path)
	if e != nil {
		return volumeInfo{}, e
	}
	if !filepath.IsAbs(existing) || strings.HasPrefix(existing, `\\`) {
		return volumeInfo{}, fmt.Errorf("only local Windows volumes are supported: %s", existing)
	}
	p, e := syscall.UTF16PtrFromString(existing)
	if e != nil {
		return volumeInfo{}, e
	}
	var mount [32768]uint16
	ok, _, er := kernel32.NewProc("GetVolumePathNameW").Call(uintptr(unsafe.Pointer(p)), uintptr(unsafe.Pointer(&mount[0])), uintptr(len(mount)))
	runtime.KeepAlive(p)
	if ok == 0 {
		return volumeInfo{}, fmt.Errorf("identify volume: %w", er)
	}
	var guid [128]uint16
	ok, _, er = kernel32.NewProc("GetVolumeNameForVolumeMountPointW").Call(uintptr(unsafe.Pointer(&mount[0])), uintptr(unsafe.Pointer(&guid[0])), uintptr(len(guid)))
	if ok == 0 {
		return volumeInfo{}, fmt.Errorf("identify volume GUID: %w", er)
	}
	// FAT/FAT32 cannot store the pinned 6.23 GB model or >4 GiB archives.
	var fs [64]uint16
	ok, _, er = kernel32.NewProc("GetVolumeInformationW").Call(uintptr(unsafe.Pointer(&mount[0])), 0, 0, 0, 0, 0, uintptr(unsafe.Pointer(&fs[0])), uintptr(len(fs)))
	if ok == 0 {
		return volumeInfo{}, fmt.Errorf("identify filesystem: %w", er)
	}
	name := syscall.UTF16ToString(fs[:])
	if strings.EqualFold(name, "FAT") || strings.EqualFold(name, "FAT32") {
		return volumeInfo{}, fmt.Errorf("FAT/FAT32 cannot hold the full portable model; use NTFS or exFAT")
	}
	var free uint64
	p, _ = syscall.UTF16PtrFromString(existing)
	ok, _, er = pDisk.Call(uintptr(unsafe.Pointer(p)), uintptr(unsafe.Pointer(&free)), 0, 0)
	runtime.KeepAlive(p)
	if ok == 0 {
		return volumeInfo{}, fmt.Errorf("query free disk space: %w", er)
	}
	return volumeInfo{syscall.UTF16ToString(guid[:]), syscall.UTF16ToString(mount[:]), free}, nil
}
