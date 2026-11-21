for p in ['backend/test_golden_offline.py', 'test_golden_offline.py']:
    with open(p, 'r', encoding='utf-8') as f:
        code = f.read()
    
    target = '    dataset_path = Path(__file__).resolve().parent / "golden_dataset.json"'
    repl = '''    root_ds = Path(__file__).resolve().parent / "golden_dataset.json"
    backend_ds = Path(__file__).resolve().parent / "backend" / "golden_dataset.json"
    dataset_path = backend_ds if backend_ds.exists() and not root_ds.exists() else root_ds'''
    
    if target in code:
        code = code.replace(target, repl, 1)
        with open(p, 'w', encoding='utf-8', newline='') as f:
            f.write(code)
        print(f"Updated {p}")
    else:
        print(f"Target not found in {p}")
