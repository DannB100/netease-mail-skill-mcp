"""Bounded document text worker. Takes bytes over stdin and never opens a document path."""

import io
import json
import secrets
import sys
import zipfile

MAX_TEXT = 200000
MAX_XML = 8 * 1024 * 1024
MAX_PAGES = 80


def limit_memory():
    import win32api
    import win32job

    job = win32job.CreateJobObject(None, "netease-mail-" + secrets.token_hex(20))
    kind = win32job.JobObjectExtendedLimitInformation
    limits = win32job.QueryInformationJobObject(job, kind)
    limits["BasicLimitInformation"]["LimitFlags"] |= win32job.JOB_OBJECT_LIMIT_PROCESS_MEMORY
    limits["ProcessMemoryLimit"] = 384 * 1024 * 1024
    win32job.SetInformationJobObject(job, kind, limits)
    win32job.AssignProcessToJobObject(job, win32api.GetCurrentProcess())
    return job


def extract(ext, raw):
    if ext == ".docx":
        from defusedxml import ElementTree

        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if len(z.infolist()) > 1500 or z.namelist().count("word/document.xml") != 1:
                raise ValueError
            info = z.getinfo("word/document.xml")
            if info.file_size > MAX_XML or info.compress_type not in (
                zipfile.ZIP_STORED,
                zipfile.ZIP_DEFLATED,
            ):
                raise ValueError
            xml = z.read(info)
        output = []
        for _, node in ElementTree.iterparse(io.BytesIO(xml), events=("end",), forbid_dtd=True):
            kind = node.tag.rsplit("}", 1)[-1]
            if kind == "t" and node.text:
                output.append(node.text)
            elif kind in ("br", "p", "tab", "tc"):
                output.append("\t" if kind in ("tab", "tc") else "\n")
            node.clear()
        value = "".join(output).strip()
        return value[:MAX_TEXT], len(value) > MAX_TEXT
    if ext != ".pdf":
        raise ValueError
    from pypdf import PdfReader

    pdf = PdfReader(io.BytesIO(raw), strict=True)
    if pdf.is_encrypted:
        raise ValueError
    total = len(pdf.pages)
    text = ""
    for i in range(min(total, MAX_PAGES)):
        text += ("\n" if i else "") + (pdf.pages[i].extract_text() or "")
        if len(text) > MAX_TEXT:
            break
    return text[:MAX_TEXT], total > MAX_PAGES or len(text) > MAX_TEXT


if __name__ == "__main__":
    try:
        job_handle = limit_memory()
        value, truncated = extract(sys.argv[1], sys.stdin.buffer.read(10 * 1024 * 1024 + 1))
        print(json.dumps({"text": value, "partial": truncated}))
    except Exception:  # noqa: BLE001 - never return document data or parser diagnostics
        sys.exit(1)
