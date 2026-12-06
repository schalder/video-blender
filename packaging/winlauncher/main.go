// Video Blender Windows launcher: extracts once, then starts the GUI (no console).
package main

import (
	"archive/zip"
	"bytes"
	_ "embed"
	"fmt"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"strings"
	"syscall"
)

//go:embed payload.zip
var payload []byte

const (
	appFolder = "Video Blender"
	marker    = ".vb-payload-1.0.17"
)

func main() {
	support, err := os.UserConfigDir()
	if err != nil {
		fatal(err)
	}
	root := filepath.Join(support, appFolder)
	markerPath := filepath.Join(root, marker)

	if _, err := os.Stat(markerPath); err != nil {
		if err := os.RemoveAll(root); err != nil && !os.IsNotExist(err) {
			fatal(err)
		}
		if err := os.MkdirAll(root, 0o755); err != nil {
			fatal(err)
		}
		if err := unzipBytes(payload, root); err != nil {
			fatal(err)
		}
		if err := os.WriteFile(markerPath, []byte("ok\n"), 0o644); err != nil {
			fatal(err)
		}
		_ = createStartMenuShortcut(root)
	}

	if err := launchApp(root); err != nil {
		fatal(err)
	}
}

func launchApp(root string) error {
	pyw := filepath.Join(root, "python", "pythonw.exe")
	script := filepath.Join(root, "desktop", "run_app.py")
	if _, err := os.Stat(pyw); err != nil {
		return fmt.Errorf("missing pythonw.exe — reinstall Video Blender")
	}
	if _, err := os.Stat(script); err != nil {
		return fmt.Errorf("missing app files — reinstall Video Blender")
	}

	cmd := exec.Command(pyw, script)
	cmd.Dir = root
	cmd.Env = append(os.Environ(),
		"PYTHONPATH="+root,
		"PATH="+filepath.Join(root, "bin")+";"+filepath.Join(root, "python")+";"+os.Getenv("PATH"),
	)
	// GUI parent → GUI child; never open a console window.
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true}
	cmd.Stdout = nil
	cmd.Stderr = nil
	return cmd.Start()
}

func createStartMenuShortcut(root string) error {
	programs := filepath.Join(os.Getenv("APPDATA"), "Microsoft", "Windows", "Start Menu", "Programs")
	if err := os.MkdirAll(programs, 0o755); err != nil {
		return err
	}
	lnk := filepath.Join(programs, "Video Blender.lnk")
	target := filepath.Join(root, "python", "pythonw.exe")
	script := filepath.Join(root, "desktop", "run_app.py")
	workDir := root
	icon := filepath.Join(root, "icon.ico")
	if _, err := os.Stat(icon); err != nil {
		icon = target
	}
	ps := fmt.Sprintf(`
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut(%q)
$s.TargetPath = %q
$s.Arguments = %q
$s.WorkingDirectory = %q
$s.IconLocation = %q
$s.Description = "Video Blender"
$s.Save()
`, lnk, target, `"`+script+`"`, workDir, icon)
	cmd := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	return cmd.Run()
}

func unzipBytes(data []byte, dest string) error {
	r, err := zip.NewReader(bytes.NewReader(data), int64(len(data)))
	if err != nil {
		return err
	}
	destClean := filepath.Clean(dest)
	for _, f := range r.File {
		name := filepath.Clean(f.Name)
		if name == "." || strings.HasPrefix(name, "..") {
			continue
		}
		target := filepath.Join(destClean, name)
		rel, err := filepath.Rel(destClean, target)
		if err != nil || strings.HasPrefix(rel, "..") {
			continue
		}
		if f.FileInfo().IsDir() {
			if err := os.MkdirAll(target, 0o755); err != nil {
				return err
			}
			continue
		}
		if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
			return err
		}
		rc, err := f.Open()
		if err != nil {
			return err
		}
		out, err := os.OpenFile(target, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, f.Mode())
		if err != nil {
			rc.Close()
			return err
		}
		_, copyErr := io.Copy(out, rc)
		out.Close()
		rc.Close()
		if copyErr != nil {
			return copyErr
		}
	}
	return nil
}

func fatal(err error) {
	msg := strings.ReplaceAll(err.Error(), `"`, `'`)
	ps := fmt.Sprintf(
		`Add-Type -AssemblyName PresentationFramework; [System.Windows.MessageBox]::Show("Video Blender failed to start:`+"\n\n"+`%s","Video Blender")`,
		msg,
	)
	cmd := exec.Command("powershell", "-NoProfile", "-NonInteractive", "-WindowStyle", "Hidden", "-Command", ps)
	cmd.SysProcAttr = &syscall.SysProcAttr{HideWindow: true, CreationFlags: 0x08000000}
	_ = cmd.Run()
	os.Exit(1)
}
