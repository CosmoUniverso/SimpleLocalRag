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
	err                  error
	desktopErr, startErr error
}

var hwnd, status, bar, cancelButton uintptr
var ctxCancel context.CancelFunc
var updates = make(chan update, 1)
var results = make(chan result, 1)
var root string
var closing bool
var portableMode bool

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
func shortcut(kind string) error {
	if kind != "DesktopDirectory" && kind != "Programs" {
		return fmt.Errorf("invalid shortcut kind")
	}
	// Do not touch links belonging to other installations. Confirm saved target.
	script := `$ErrorActionPreference='Stop'; $p=[Environment]::GetFolderPath($env:SLR_SETUP_SHORTCUT_KIND); if ([string]::IsNullOrWhiteSpace($p) -or -not (Test-Path -LiteralPath $p -PathType Container)) {throw 'Known folder unavailable'}; $link=Join-Path $p 'SimpleLocalRAG v0.9.2-dev.lnk'; if (Test-Path -LiteralPath $link) {throw 'Link already exists (not overwritten)'}; $w=New-Object -ComObject WScript.Shell; $s=$w.CreateShortcut($link); $s.TargetPath=Join-Path $env:SLR_SETUP_ROOT 'SimpleLocalRAG.exe'; $s.WorkingDirectory=$env:SLR_SETUP_ROOT; $s.Save(); if (-not (Test-Path -LiteralPath $link -PathType Leaf)) {throw 'Link missing after save'}; $check=$w.CreateShortcut($link); if ($check.TargetPath -ne $s.TargetPath -or $check.WorkingDirectory -ne $s.WorkingDirectory) {throw 'Link target verification failed'}`
	system := os.Getenv("SystemRoot")
	if !filepath.IsAbs(system) {
		return fmt.Errorf("SystemRoot unavailable")
	}
	cmd := exec.Command(filepath.Join(system, "System32", "WindowsPowerShell", "v1.0", "powershell.exe"), "-NoProfile", "-NonInteractive", "-Command", script)
	cmd.Env = append(os.Environ(), "SLR_SETUP_ROOT="+root, "SLR_SETUP_SHORTCUT_KIND="+kind)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	if _, err := cmd.CombinedOutput(); err != nil {
		return fmt.Errorf("%s shortcut unavailable or already exists (not overwritten): %w", kind, err)
	}
	return nil
}
func wndProc(h uintptr, m uint32, wp, lp uintptr) uintptr {
	if selecting {
		return selectionProc(h, m, wp, lp)
	}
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
			note += "\n\n" + shortcutNote(portableMode, r.desktopErr, r.startErr)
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
func control(parent uintptr, class, text string, style uintptr, x, y, cw, ch int, id uintptr) uintptr {
	c, _ := syscall.UTF16PtrFromString(class)
	t, _ := syscall.UTF16PtrFromString(text)
	h, _, _ := pCreate.Call(0, uintptr(unsafe.Pointer(c)), uintptr(unsafe.Pointer(t)), style, uintptr(x), uintptr(y), uintptr(cw), uintptr(ch), parent, id, 0, 0)
	runtime.KeepAlive(c)
	runtime.KeepAlive(t)
	f, _, _ := pFont.Call(17)
	pSend.Call(h, 0x0030, f, 1)
	return h
}
func main() {
	runtime.LockOSThread()
	if len(assets) == 0 || exeSHA == "" || manifestSHA == "" || expandedArchiveBytes == 0 {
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
	cache := filepath.Join(local, "SimpleLocalRAG-Setup", "v0.9.2-dev")
	choice, cli, err := parseChoice(os.Args[1:])
	if err != nil {
		msg(0, err.Error(), 0x10)
		return
	}
	ic := initCC{8, 0x20}
	pInit.Call(uintptr(unsafe.Pointer(&ic)))
	instance, _, _ := pGetModule.Call(0)
	cursor, _, _ := pLoadCursor.Call(0, 32512)
	class, _ := syscall.UTF16PtrFromString("SLRSetupV092Window")
	wc := wndClass{Size: uint32(unsafe.Sizeof(wndClass{})), WndProc: syscall.NewCallback(wndProc), Instance: instance, Cursor: cursor, Background: 6, ClassName: class}
	registered, _, err := pRegister.Call(uintptr(unsafe.Pointer(&wc)))
	if registered == 0 {
		msg(0, fmt.Sprint(err), 0x10)
		return
	}
	if !cli {
		var ok bool
		choice, ok = chooseInstallation(instance, class, local, source, cache)
		if !ok {
			return
		}
	}
	root = choice.Root
	portableMode = choice.Portable
	if err := validateDestination(root, cache); err != nil {
		msg(0, err.Error(), 0x10)
		return
	}
	needs, err := planSpace(root, cache, source, windowsVolume)
	if err != nil {
		msg(0, err.Error(), 0x10)
		return
	}
	summary, err := checkSpace(needs)
	if err != nil {
		msg(0, err.Error()+"\n\n"+summary, 0x10)
		return
	}
	mode := "Standard"
	if portableMode {
		mode = "Portable"
	}
	if msg(0, "Install "+candidateLabel+" (Windows x64)?\n\nMode: "+mode+"\nDestination: "+root+"\nDownload cache: "+cache+"\n\n"+summary+"\n\nMissing archives are downloaded with pinned checksums. PyTorch files use the official supplier wheel. The model downloads inside the app if missing. No administrator rights needed.", 0x24) != 6 {
		return
	}
	ctx, cancel := context.WithCancel(context.Background())
	ctxCancel = cancel
	defer cancel()
	sw, _, _ := pGetMetrics.Call(0)
	sh, _, _ := pGetMetrics.Call(1)
	title, _ := syscall.UTF16PtrFromString("SimpleLocalRAG v0.9.2-dev - Setup")
	hwnd, _, err = pCreate.Call(0, uintptr(unsafe.Pointer(class)), uintptr(unsafe.Pointer(title)), 0x00CA0000, (sw-560)/2, (sh-220)/2, 560, 220, 0, 0, instance, 0)
	runtime.KeepAlive(class)
	runtime.KeepAlive(title)
	if hwnd == 0 {
		msg(0, fmt.Sprint(err), 0x10)
		return
	}
	control(hwnd, "STATIC", "Installing SimpleLocalRAG v0.9.2-dev", 0x50000000, 20, 16, 510, 25, 0)
	status = control(hwnd, "STATIC", "Preparing installation...", 0x50000000, 20, 50, 510, 32, 0)
	bar = control(hwnd, "msctls_progress32", "", 0x50000000, 20, 88, 505, 20, 0)
	cancelButton = control(hwnd, "BUTTON", "Cancel", 0x50010000, 420, 122, 105, 28, 101)
	pShow.Call(hwnd, 5)
	pUpdate.Call(hwnd)
	pSetTimer.Call(hwnd, 1, 150, 0)
	pSetFocus.Call(cancelButton)
	go func() {
		e := installWithSpace(ctx, root, cache, source, report, func() error {
			needs, err := planSpace(root, cache, source, windowsVolume)
			if err != nil {
				return err
			}
			_, err = checkSpace(needs)
			return err
		})
		r := result{err: e}
		if e == nil && !portableMode {
			r.desktopErr = shortcut("DesktopDirectory")
			r.startErr = shortcut("Programs")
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
