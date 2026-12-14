//go:build windows

package main

import (
	"context"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"runtime"
	"syscall"
	"unsafe"
)

var user32 = syscall.NewLazyDLL("user32.dll")
var kernel32 = syscall.NewLazyDLL("kernel32.dll")
var gdi32 = syscall.NewLazyDLL("gdi32.dll")
var comctl = syscall.NewLazyDLL("comctl32.dll")
var pMessageBox = user32.NewProc("MessageBoxW")
var pDefWindow = user32.NewProc("DefWindowProcW")
var pSetWindowText = user32.NewProc("SetWindowTextW")
var pSend = user32.NewProc("SendMessageW")
var pCreate = user32.NewProc("CreateWindowExW")
var pDestroy = user32.NewProc("DestroyWindow")
var pPostQuit = user32.NewProc("PostQuitMessage")
var pSetTimer = user32.NewProc("SetTimer")
var pEnable = user32.NewProc("EnableWindow")
var pSetFocus = user32.NewProc("SetFocus")
var pGetModule = kernel32.NewProc("GetModuleHandleW")
var pRegister = user32.NewProc("RegisterClassExW")
var pGetMessage = user32.NewProc("GetMessageW")
var pTranslate = user32.NewProc("TranslateMessage")
var pDispatch = user32.NewProc("DispatchMessageW")
var pShow = user32.NewProc("ShowWindow")
var pUpdate = user32.NewProc("UpdateWindow")
var pGetMetrics = user32.NewProc("GetSystemMetrics")
var pLoadCursor = user32.NewProc("LoadCursorW")
var pFont = gdi32.NewProc("GetStockObject")
var pDisk = kernel32.NewProc("GetDiskFreeSpaceExW")
var pInit = comctl.NewProc("InitCommonControlsEx")

// UTF16 pointers are used only during synchronous native calls.
func msg(hwnd uintptr, s string, flags uintptr) uintptr {
	t, _ := syscall.UTF16PtrFromString(s)
	c, _ := syscall.UTF16PtrFromString("SimpleLocalRAG Setup")
	r, _, _ := pMessageBox.Call(hwnd, uintptr(unsafe.Pointer(t)), uintptr(unsafe.Pointer(c)), flags)
	runtime.KeepAlive(t)
	runtime.KeepAlive(c)
	return r
}
func setText(h uintptr, s string) {
	p, _ := syscall.UTF16PtrFromString(s)
	pSetWindowText.Call(h, uintptr(unsafe.Pointer(p)))
	runtime.KeepAlive(p)
}

type wndClass struct {
	Size, Style                        uint32
	WndProc                            uintptr
	ClsExtra, WndExtra                 int32
	Instance, Icon, Cursor, Background uintptr
	MenuName, ClassName                *uint16
	IconSmall                          uintptr
}
type point struct{ X, Y int32 }
type message struct {
	Hwnd           uintptr
	Message        uint32
	WParam, LParam uintptr
	Time           uint32
	Pt             point
	Private        uint32
}
type initCC struct{ Size, ICC uint32 }
type result struct {
	err         error
	shortcutErr error
}

var hwnd, status, bar, cancelButton uintptr
var ctxCancel context.CancelFunc
var updates = make(chan update, 1)
var results = make(chan result, 1)
var root string
var closing bool

func report(text string, n int) {
	select {
	case <-updates:
	default:
	}
	select {
	case updates <- update{text, n}:
	default:
	}
}
func launch() error {
	cmd := exec.Command(filepath.Join(root, "SimpleLocalRAG.exe"))
	cmd.Dir = root
	return cmd.Start()
}
func shortcut() error {
	// Built-in Windows PowerShell, without user interaction or policy override.
	script := `$ErrorActionPreference='Stop'; $p=[Environment]::GetFolderPath('DesktopDirectory'); $s=(New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $p 'SimpleLocalRAG v0.9.1 Early Release.lnk')); $s.TargetPath=Join-Path $env:SLR_SETUP_ROOT 'SimpleLocalRAG.exe'; $s.WorkingDirectory=$env:SLR_SETUP_ROOT; $s.Save()`
	system := os.Getenv("SystemRoot")
	if system == "" {
		return fmt.Errorf("SystemRoot missing")
	}
	cmd := exec.Command(filepath.Join(system, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script)
	cmd.Env = append(os.Environ(), "SLR_SETUP_ROOT="+root)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return cmd.Run()
}
func wndProc(h uintptr, m uint32, wp, lp uintptr) uintptr {
	switch m {
	case 0x0111:
		if wp&0xffff == 101 {
			requestCancel()
			return 0
		}
	case 0x0010:
		requestCancel()
		return 0
	case 0x0002:
		pPostQuit.Call(0)
		return 0
	case 0x0113:
		select {
		case u := <-updates:
			setText(status, u.Text)
			pSend.Call(bar, 0x0402, uintptr(u.Percent), 0)
		default:
		}
		select {
		case r := <-results:
			if r.err != nil {
				msg(h, "Setup stopped. No existing installation was overwritten.\n\n"+r.err.Error()+"\n\nReopen Setup to retry/resume.", 0x10)
				pDestroy.Call(h)
				return 0
			}
			setText(status, "Installation complete.")
			pSend.Call(bar, 0x0402, 100, 0)
			note := "Installed in:\n" + root + "\n\nBonsai 2.5 (6.23 GB) will download inside the app if missing."
			if r.shortcutErr != nil {
				note += "\n\nDesktop shortcut could not be created. Open SimpleLocalRAG.exe from the installation folder."
			} else {
				note += "\n\nDesktop shortcut created."
			}
			if msg(h, note+"\n\nLaunch SimpleLocalRAG now?", 0x24) == 6 {
				if e := launch(); e != nil {
					msg(h, e.Error(), 0x10)
				}
			}
			pDestroy.Call(h)
			return 0
		default:
		}
		return 0
	}
	r, _, _ := pDefWindow.Call(h, uintptr(m), wp, lp)
	return r
}
func requestCancel() {
	if closing {
		return
	}
	if msg(hwnd, "Cancel setup? Verified downloads and partial downloads are kept for the next run.", 0x24) == 6 {
		closing = true
		ctxCancel()
		setText(status, "Cancelling safely...")
		pEnable.Call(cancelButton, 0)
	}
}
func control(class, text string, style uintptr, x, y, cw, ch int, id uintptr) uintptr {
	c, _ := syscall.UTF16PtrFromString(class)
	t, _ := syscall.UTF16PtrFromString(text)
	h, _, _ := pCreate.Call(0, uintptr(unsafe.Pointer(c)), uintptr(unsafe.Pointer(t)), style, uintptr(x), uintptr(y), uintptr(cw), uintptr(ch), hwnd, id, 0, 0)
	runtime.KeepAlive(c)
	runtime.KeepAlive(t)
	f, _, _ := pFont.Call(17)
	pSend.Call(h, 0x0030, f, 1)
	return h
}
func main() {
	runtime.LockOSThread()
	if len(assets) == 0 || exeSHA == "" || manifestSHA == "" {
		msg(0, "This Setup build has no verified candidate archives configured.", 0x10)
		return
	}
	setup, err := os.Executable()
	if err != nil {
		msg(0, "Cannot locate the Setup folder.", 0x10)
		return
	}
	source := filepath.Dir(setup)
	local := os.Getenv("LOCALAPPDATA")
	if local == "" || !filepath.IsAbs(local) {
		msg(0, "LOCALAPPDATA unavailable.", 0x10)
		return
	}
	root = filepath.Join(local, "Programs", "SimpleLocalRAG-v0.9.1")
	portableMode := false
	if len(os.Args) > 1 {
		if len(os.Args) != 3 || os.Args[1] != "--portable" || !filepath.IsAbs(os.Args[2]) {
			msg(0, "Usage: Setup.exe --portable <new absolute directory>", 0x10)
			return
		}
		portableMode = true
		root = filepath.Clean(os.Args[2])
		if _, e := os.Lstat(root); !os.IsNotExist(e) {
			msg(0, "Portable destination must not exist; no overwrite.", 0x10)
			return
		}
	}
	cache := filepath.Join(local, "SimpleLocalRAG-Setup", "v0.9.1")
	if _, e := os.Lstat(root); !os.IsNotExist(e) {
		h, err := hashFile(context.Background(), filepath.Join(root, "SimpleLocalRAG.exe"))
		if err == nil && h == exeSHA {
			if msg(0, "SimpleLocalRAG v0.9.1 Early Release is already installed. Open it?", 0x24) == 6 {
				if e := launch(); e != nil {
					msg(0, e.Error(), 0x10)
				}
			}
		} else {
			msg(0, "An installation folder already exists. Setup will not overwrite it.\n"+root, 0x30)
		}
		return
	}
	if msg(0, "Install "+candidateLabel+" (Windows x64)?\n\nSetup downloads missing verified archives from GitHub Releases. You can also keep all portable ZIPs beside Setup. Required PyTorch runtime files are obtained directly from the official PyTorch wheel, not from GitHub, under their respective supplier terms (see README and THIRD_PARTY_NOTICES). You may also place the exact official wheel next to Setup. Bonsai may download 6.23 GB on first app launch.\nBonsai can use CPU/RAM or a compatible NVIDIA GPU.\nRecommended: 30 GB free disk space.\n\nDestination:\n"+root+"\n\nNo administrator rights needed.", 0x24) != 6 {
		return
	}
	var free uint64
	lp, _ := syscall.UTF16PtrFromString(local)
	ok, _, _ := pDisk.Call(uintptr(unsafe.Pointer(lp)), uintptr(unsafe.Pointer(&free)), 0, 0)
	runtime.KeepAlive(lp)
	if ok != 0 && free < 30_000_000_000 {
		if msg(0, fmt.Sprintf("Only %.1f GB free. Setup and the model may need more space. Continue anyway?", float64(free)/1e9), 0x34) != 6 {
			return
		}
	}
	ctx, cancel := context.WithCancel(context.Background())
	ctxCancel = cancel
	defer cancel()
	ic := initCC{8, 0x20}
	pInit.Call(uintptr(unsafe.Pointer(&ic)))
	instance, _, _ := pGetModule.Call(0)
	cursor, _, _ := pLoadCursor.Call(0, 32512)
	class, _ := syscall.UTF16PtrFromString("SLRSetupCpuP0Window")
	wc := wndClass{Size: uint32(unsafe.Sizeof(wndClass{})), WndProc: syscall.NewCallback(wndProc), Instance: instance, Cursor: cursor, Background: 6, ClassName: class}
	r, _, err := pRegister.Call(uintptr(unsafe.Pointer(&wc)))
	if r == 0 {
		msg(0, fmt.Sprint(err), 0x10)
		return
	}
	sw, _, _ := pGetMetrics.Call(0)
	sh, _, _ := pGetMetrics.Call(1)
	title, _ := syscall.UTF16PtrFromString("SimpleLocalRAG v0.9.1 Early Release - Setup")
	hwnd, _, err = pCreate.Call(0, uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(title)), 0x00CA0000, (sw-560)/2, (sh-220)/2, 560, 220, 0, 0, instance, 0)
	runtime.KeepAlive(class)
	runtime.KeepAlive(title)
	if hwnd == 0 {
		msg(0, fmt.Sprint(err), 0x10)
		return
	}
	control("STATIC", "Installing SimpleLocalRAG v0.9.1 Early Release", 0x50000000, 20, 16, 510, 25, 0)
	status = control("STATIC", "Preparing installation...", 0x50000000, 20, 50, 510, 32, 0)
	bar = control("msctls_progress32", "", 0x50000000, 20, 88, 505, 20, 0)
	cancelButton = control("BUTTON", "Cancel", 0x50010000, 420, 122, 105, 28, 101)
	pShow.Call(hwnd, 5)
	pUpdate.Call(hwnd)
	pSetTimer.Call(hwnd, 1, 150, 0)
	pSetFocus.Call(cancelButton)
	go func() {
		e := install(ctx, root, cache, source, report)
		r := result{err: e}
		if e == nil && !portableMode {
			r.shortcutErr = shortcut()
		}
		results <- r
	}()
	var m message
	for {
		r, _, _ := pGetMessage.Call(uintptr(unsafe.Pointer(&m)), 0, 0, 0)
		if int32(r) <= 0 {
			break
		}
		pTranslate.Call(uintptr(unsafe.Pointer(&m)))
		pDispatch.Call(uintptr(unsafe.Pointer(&m)))
	}
}
