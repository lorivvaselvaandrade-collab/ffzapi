Set fso = CreateObject("Scripting.FileSystemObject")
Set shell = CreateObject("WScript.Shell")

baseDir = fso.GetParentFolderName(WScript.ScriptFullName)
shell.CurrentDirectory = baseDir

venvPythonW = baseDir & "\.venv\Scripts\pythonw.exe"
If fso.FileExists(venvPythonW) Then
    shell.Run """" & venvPythonW & """ """ & baseDir & "\app.py""", 0, False
Else
    shell.Run "pythonw """ & baseDir & "\app.py""", 0, False
End If
