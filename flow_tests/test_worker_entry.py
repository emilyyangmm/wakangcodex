import pathlib,subprocess,sys,unittest,tempfile
class ProductionEntryTests(unittest.TestCase):
 def test_script_entry_exposes_project_package(self):
  root=pathlib.Path(__file__).resolve().parents[1]
  code="import runpy,sys;sys.argv=['smart_machine.py','--help'];\ntry:runpy.run_path("+repr(str(root/'tools/smart_machine.py'))+",run_name='__main__')\nexcept SystemExit as e:assert e.code==0\nfrom tools.theme_catalog import allows\n"
  p=subprocess.run([sys.executable,'-c',code],cwd=tempfile.gettempdir(),capture_output=True,text=True)
  self.assertEqual(p.returncode,0,p.stderr[-1500:])
if __name__=='__main__':unittest.main()
