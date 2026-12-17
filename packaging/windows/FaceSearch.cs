// Face Search launcher ("Face Search.exe"): starts the bundled, signed Python with the app.
// Built automatically by build.bat (the version info is added from the VERSION file).
using System;
using System.Diagnostics;
using System.IO;
using System.Windows.Forms;

static class Launcher
{
    [STAThread]
    static void Main()
    {
        string root = AppDomain.CurrentDomain.BaseDirectory;
        string app = Path.Combine(root, "app");
        string python = Path.Combine(app, "python", "pythonw.exe");
        string script = Path.Combine(app, "face_search.py");

        if (!File.Exists(python) || !File.Exists(script))
        {
            MessageBox.Show("The \"app\" folder is missing.\n\nCopy the WHOLE FaceSearch folder, not only \"Face Search.exe\".\n\n" +
                            "Le dossier \"app\" est introuvable.\nCopiez TOUT le dossier FaceSearch, pas seulement \"Face Search.exe\".",
                            "Face Search", MessageBoxButtons.OK, MessageBoxIcon.Error);
            return;
        }

        // -E -s: ignore any other Python installed on the PC, use only the bundled one
        var psi = new ProcessStartInfo(python, "-E -s \"" + script + "\"");
        psi.WorkingDirectory = app;
        psi.UseShellExecute = false;
        try
        {
            Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Face Search could not start:\n" + e.Message, "Face Search",
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
        }
    }
}
