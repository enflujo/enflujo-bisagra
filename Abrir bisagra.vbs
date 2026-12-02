Option Explicit
Dim sh, fs, base
Set sh = CreateObject("WScript.Shell")
Set fs = CreateObject("Scripting.FileSystemObject")
base = fs.GetParentFolderName(WScript.ScriptFullName)
sh.CurrentDirectory = base
sh.Run Chr(34) & base & "\.venv\Scripts\pythonw.exe" & Chr(34) & " -m bisagra_escritorio.aplicacion", 0, False
