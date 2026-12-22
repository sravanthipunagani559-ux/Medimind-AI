# Fictional sample report

Generate the included PDF by running:

```powershell
python -c "import fitz; d=fitz.open(); p=d.new_page(); p.insert_text((72,72),'FICTIONAL LABORATORY REPORT\nPatient: Synthetic Demo Patient\nHemoglobin: 12.8 g/dL\nReference range: 12.0-15.5 g/dL\nCholesterol: 168 mg/dL\nReference range: Below 200 mg/dL\n\nEducational sample only. Not a real patient report.'); d.save('sample_reports/fictional-lab-report.pdf')"
```
