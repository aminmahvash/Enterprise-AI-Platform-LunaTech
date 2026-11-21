import os, sys, re

# 1. Patch executor.py
exec_path = r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\executor.py'
with open(exec_path, 'r', encoding='utf-8') as f:
    exec_content = f.read()

target1 = """        norm_name = str(name or '').translate(str.maketrans('يىك', 'ییک')).replace('‌', ' ').strip()
        variants = list(dict.fromkeys([name, norm_name, str(name or '').translate(str.maketrans('ییک', 'يىك'))]))"""

rep1 = """        import re
        norm_name = str(name or '').translate(str.maketrans('يىك', 'ییک')).replace('‌', ' ').strip()
        stripped_prefix = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\\s+', '', norm_name).strip()
        raw_variants = [name, norm_name, str(name or '').translate(str.maketrans('ییک', 'يىك'))]
        if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
            raw_variants.extend([stripped_prefix, stripped_prefix.translate(str.maketrans('ییک', 'يىك'))])
        variants = list(dict.fromkeys(raw_variants))"""

target1_like = """        if not matches and len(norm_name) >= 3:
            escaped_name = norm_name.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]')
            for edge,target,label,poly in resolved_edges:
                _, qualified, _ = self._mapping(edge['to'])
                like_pat = f"%{escaped_name}%"
                rows, _ = self._execute(f'SELECT TOP 6 {self._qi(target["id_column"])} AS customer_id, '
                    f'{self._qi(label)} AS name FROM {qualified} WHERE {self._qi(label)} LIKE ? ORDER BY {self._qi(target["id_column"])}',
                    [like_pat], edge['to'], 6)
                for row in rows:
                    cid = normalize_canonical_guid(row.get('customer_id'))
                    if not cid: raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
                    if not any(m[0]==cid for m in matches):
                        matches.append((cid,int(poly['to_type_value']),row['name']))"""

rep1_like = """        if not matches and len(norm_name) >= 3:
            search_candidates = [norm_name]
            if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
                search_candidates.append(stripped_prefix)
            for cand in search_candidates:
                if matches:
                    break
                escaped_name = cand.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]')
                for edge,target,label,poly in resolved_edges:
                    _, qualified, _ = self._mapping(edge['to'])
                    like_pat = f"%{escaped_name}%"
                    rows, _ = self._execute(f'SELECT TOP 6 {self._qi(target["id_column"])} AS customer_id, '
                        f'{self._qi(label)} AS name FROM {qualified} WHERE {self._qi(label)} LIKE ? ORDER BY {self._qi(target["id_column"])}',
                        [like_pat], edge['to'], 6)
                    for row in rows:
                        cid = normalize_canonical_guid(row.get('customer_id'))
                        if not cid: raise CatalogConfigError('شناسهٔ مشتری معتبر نیست.')
                        if not any(m[0]==cid for m in matches):
                            matches.append((cid,int(poly['to_type_value']),row['name']))"""

assert target1 in exec_content, "target1 not found in executor.py"
assert target1_like in exec_content, "target1_like not found in executor.py"
new_exec = exec_content.replace(target1, rep1, 1).replace(target1_like, rep1_like, 1)
with open(exec_path, 'w', encoding='utf-8', newline='') as f:
    f.write(new_exec)
print("executor.py patched successfully.")

# 2. Patch sales_documents.py
sd_path = r'C:\Lunatech\review_out\dynamics-dialogue-stage2-20261103\worktree\backend\app\sql_agent\sales_documents.py'
with open(sd_path, 'r', encoding='utf-8') as f:
    sd_content = f.read()

target2 = """    norm_name = str(p['name'] or '').translate(str.maketrans('يىك', 'ییک')).replace('‌', ' ').strip()
    if norm_name != p['name']:
        rows,_=read(service,target,[key,column],'['+column+'] = ?',[norm_name],2)
        if len(rows)==1:return rows[0][key]
        if len(rows)>1:return None
    if len(norm_name) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] LIKE ?',[f'%{norm_name}%'],2)
        if len(rows)==1:return rows[0][key]
    return None"""

rep2 = """    import re
    norm_name = str(p['name'] or '').translate(str.maketrans('يىك', 'ییک')).replace('‌', ' ').strip()
    if norm_name != p['name']:
        rows,_=read(service,target,[key,column],'['+column+'] = ?',[norm_name],2)
        if len(rows)==1:return rows[0][key]
        if len(rows)>1:return None
    stripped_prefix = re.sub(r'^(?:شرکت|کارخانه|موسسه|مؤسسه|سازمان|فروشگاه)\\s+', '', norm_name).strip()
    if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] = ?',[stripped_prefix],2)
        if len(rows)==1:return rows[0][key]
        if len(rows)>1:return None
    if len(norm_name) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] LIKE ?',[f'%{norm_name}%'],2)
        if len(rows)==1:return rows[0][key]
    if stripped_prefix and stripped_prefix != norm_name and len(stripped_prefix) >= 3:
        rows,_=read(service,target,[key,column],'['+column+'] LIKE ?',[f'%{stripped_prefix}%'],2)
        if len(rows)==1:return rows[0][key]
    return None"""

assert target2 in sd_content, "target2 not found in sales_documents.py"
new_sd = sd_content.replace(target2, rep2, 1)
with open(sd_path, 'w', encoding='utf-8', newline='') as f:
    f.write(new_sd)
print("sales_documents.py patched successfully.")
