import io,csv,hashlib,json,zipfile
from flask import abort
from openpyxl import load_workbook

def parse(data,columns,day,cents):
    try:
        if data.startswith(b'PK'):
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                if sum(f.file_size for f in z.infolist())>8000000:abort(400)
            wb=load_workbook(io.BytesIO(data),read_only=True)
            source=wb.active.iter_rows(values_only=True,max_col=50,max_row=502)
        else:
            source=csv.reader(io.StringIO(data.decode('utf-8-sig')))
        header=[str(h).strip() for h in next(source)]
        names=[n.strip() for n in columns.split(',')]
        if len(names)!=5 or len(set(names))!=5 or any(header.count(n)!=1 for n in names):abort(400,'Map five unique headers in the displayed order.')
        idx=[header.index(n) for n in names]
        result=[]
        seen=set()
        for n,row in enumerate(source,2):
            if not any(row):continue
            if n>501:abort(400,'Maximum 500 rows')
            ref,title,d,category,amount=[str(row[i] if row[i]!=None else '').strip() for i in idx]
            ref=ref.upper()
            if not all((ref,title,d,category,amount)) or ref in seen or category not in ('Income','Expense','Cash in','Cash out'):abort(400,f'Check line {n} for missing data, duplicate references or category.')
            seen.add(ref)
            value=cents(amount)
            if value<=0:abort(400,'Use positive values and specify the category.')
            result.append([ref,title,day(d.removesuffix(' 00:00:00')),category,value])
        if not result:abort(400,'No entries')
        return result
    except (ValueError,IndexError,StopIteration,KeyError,zipfile.BadZipFile,csv.Error):
        abort(400,'Invalid import. Check headers, amounts and ISO dates.')
