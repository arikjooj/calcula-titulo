# -*- coding: utf-8 -*-
"""
Bola de Neve - simulador de renda fixa
Tesouro Direto + Debentures (ANBIMA) + LCI/LCA/CDB/caixinhas cadastradas por voce.
So usa a biblioteca padrao do Python (tkinter, urllib, csv, json).
"""
import csv
import io
import json
import os
import re
import sys
import threading
import unicodedata
import urllib.request
import uuid
from datetime import date, datetime, timedelta
import tkinter as tk
from tkinter import ttk, messagebox

# ----------------------------------------------------------------- arquivos
APP = "BolaDeNeve"
if os.getenv("APPDATA"):
    DIR = os.path.join(os.getenv("APPDATA"), APP)
else:
    DIR = os.path.join(os.path.expanduser("~"), "." + APP)
os.makedirs(DIR, exist_ok=True)
F_MERCADO = os.path.join(DIR, "mercado.json")
F_CARTEIRA = os.path.join(DIR, "carteira.json")

# ----------------------------------------------------------------- fontes
URL_TD_JSON = ("https://www.tesourodireto.com.br/json/br/com/b3/tesourodireto/"
               "service/api/treasurybondsinfo.json")
URL_TD_CSV = ("https://www.tesourotransparente.gov.br/ckan/dataset/"
              "df56aa42-484a-4a59-8184-7676580c81e3/resource/"
              "796d2059-14e9-44e3-80c9-2d9e30b405c1/download/PrecoTaxaTesouroDireto.csv")
URL_ANBIMA = ["https://www.anbima.com.br/informacoes/merc-sec-debentures/arqs/db{}.txt",
              "https://www.anbima.com.br/merc_sec_debentures/arqs/db{}.txt"]
URL_SGS = "https://api.bcb.gov.br/dados/serie/bcdata.sgs.{}/dados/ultimos/1?formato=json"
SGS = {"selic": 1178, "cdi": 4389, "ipca": 13522}  # Selic e CDI anualizados base 252; IPCA 12 meses
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                         "(KHTML, like Gecko) Chrome/120 Safari/537.36",
           "Accept": "*/*"}

IDX_NOME = {"PRE": "Prefixado", "SELIC": "Selic +", "CDI_PCT": "% do CDI",
            "CDI_SPREAD": "CDI +", "IPCA": "IPCA +", "IGPM": "IGP-M +"}
PREMISSAS_PADRAO = {"selic": 15.0, "cdi": 14.9, "ipca": 4.5, "igpm": 4.5, "custodia": 0.20}


# ================================================================= utilidades
def sem_acento(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c))


def num(s):
    """'1.234,56' / '12,5' / '12.5' / 12.5 -> float"""
    if isinstance(s, (int, float)):
        return float(s)
    s = str(s).strip().replace("%", "").replace("R$", "").strip()
    if not s or s in ("-", "--", "N/D"):
        raise ValueError("vazio")
    if "," in s:
        s = s.replace(".", "").replace(",", ".")
    return float(s)


def para_data(s):
    if isinstance(s, date):
        return s
    s = str(s).strip()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    m = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", s)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    m = re.fullmatch(r"(\d{2})(\d{2})(\d{4})", s)
    if m:
        return date(int(m.group(3)), int(m.group(2)), int(m.group(1)))
    raise ValueError("data invalida: " + s)


def br_data(d):
    return para_data(d).strftime("%d/%m/%Y")


def brl(v):
    t = f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return "R$ " + t


def brl_curto(v):
    if abs(v) >= 1e6:
        return f"R$ {v / 1e6:.1f} mi".replace(".", ",")
    if abs(v) >= 1e3:
        return f"R$ {v / 1e3:.1f} mil".replace(".", ",")
    return f"R$ {v:.0f}"


def pct(v, casas=2):
    return f"{v:.{casas}f}".replace(".", ",") + "%"


def txt_taxa(idx, taxa):
    if idx == "CDI_PCT":
        return f"{pct(taxa)} do CDI"
    if idx == "PRE":
        return f"{pct(taxa)} a.a."
    return f"{IDX_NOME.get(idx, idx)} {pct(taxa)}"


DATA_DIARIA = date(2099, 12, 31)  # caixinha / liquidez diaria: sem vencimento


def diaria(venc):
    return para_data(venc) >= DATA_DIARIA


def txt_venc(venc):
    return "liquidez diária" if diaria(venc) else br_data(venc)


def txt_valor(p):
    n = int(p.get("meses") or 1)
    return brl(float(p["valor"])) + (f" × {n}" if n > 1 else "")


def recurso(nome):
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, nome)


def ler_json(caminho, padrao):
    try:
        with open(caminho, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return padrao


def gravar_json(caminho, obj):
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    os.replace(tmp, caminho)


# ================================================================= dias uteis
def pascoa(a):
    g = a % 19
    b, c = divmod(a, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    h = (19 * g + b - d - (b - f + 1) // 3 + 15) % 30
    i, k = divmod(c, 4)
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (g + 11 * h + 22 * l) // 451
    mes, dia = divmod(h + l - 7 * m + 114, 31)
    return date(a, mes, dia + 1)


def feriados(a):
    p = pascoa(a)
    fs = {date(a, 1, 1), p - timedelta(48), p - timedelta(47), p - timedelta(2),
          date(a, 4, 21), date(a, 5, 1), p + timedelta(60), date(a, 9, 7),
          date(a, 10, 12), date(a, 11, 2), date(a, 11, 15), date(a, 12, 25)}
    if a >= 2024:
        fs.add(date(a, 11, 20))
    return fs


_BASE = date(2000, 1, 1)
_FIM = date(2101, 1, 1)


def _acumulado():
    fer = set()
    for a in range(_BASE.year, _FIM.year):
        fer |= feriados(a)
    n_dias = (_FIM - _BASE).days
    cum, n = [0] * (n_dias + 1), 0
    for i in range(n_dias):
        cum[i] = n
        d = _BASE + timedelta(i)
        if d.weekday() < 5 and d not in fer:
            n += 1
    cum[n_dias] = n
    return cum


_CUM = _acumulado()


def dias_uteis(d1, d2):
    """dias uteis em [d1, d2) - negativo se d2 < d1"""
    i1 = min(max((d1 - _BASE).days, 0), len(_CUM) - 1)
    i2 = min(max((d2 - _BASE).days, 0), len(_CUM) - 1)
    return _CUM[i2] - _CUM[i1]


# ================================================================= calculos
IOF = [96, 93, 90, 86, 83, 80, 76, 73, 70, 66, 63, 60, 56, 53, 50, 46, 43, 40, 36, 33,
       30, 26, 23, 20, 16, 13, 10, 6, 3]


def aliquota_ir(dias):
    if dias <= 180:
        return 0.225
    if dias <= 360:
        return 0.20
    if dias <= 720:
        return 0.175
    return 0.15


def fator(idx, taxa, d1, d2, prem):
    n = dias_uteis(d1, d2) / 252.0
    t = taxa / 100.0
    if idx == "PRE":
        return (1 + t) ** n
    if idx == "SELIC":
        return ((1 + prem["selic"] / 100) * (1 + t)) ** n
    if idx == "CDI_SPREAD":
        return ((1 + prem["cdi"] / 100) * (1 + t)) ** n
    if idx == "CDI_PCT":
        cdi_dia = (1 + prem["cdi"] / 100) ** (1 / 252) - 1
        return (1 + cdi_dia * t) ** (n * 252)
    if idx == "IPCA":
        return ((1 + prem["ipca"] / 100) * (1 + t)) ** n
    if idx == "IGPM":
        return ((1 + prem["igpm"] / 100) * (1 + t)) ** n
    raise ValueError("indexador desconhecido: " + str(idx))


def somar_meses(d, n):
    m = d.month - 1 + n
    a, m = d.year + m // 12, m % 12 + 1
    dias_mes = (date(a + (m == 12), m % 12 + 1, 1) - timedelta(days=1)).day
    return date(a, m, min(d.day, dias_mes))


def aportes(p):
    """Quebra uma aplicacao repetida (meses > 1) em aportes mensais ate o vencimento."""
    ap, venc = para_data(p["data_aplicacao"]), para_data(p["vencimento"])
    out = []
    for k in range(int(p.get("meses") or 1)):
        d = somar_meses(ap, k)
        if d >= venc:
            break
        out.append(dict(p, meses=1, valor_app=None, data_app=None, data_aplicacao=d.isoformat()))
    return out


def projetar(p, alvo, prem):
    """Valor de uma aplicacao (ou de todos os aportes mensais dela) na data alvo.
    None se nada foi aplicado ainda."""
    alvo = para_data(alvo)
    if int(p.get("meses") or 1) > 1:
        subs = aportes(p)
        if p.get("valor_app"):
            d_app = para_data(p["data_app"])
            antes = [s for s in subs if para_data(s["data_aplicacao"]) <= d_app]
            est = sum(projetar(s, d_app, prem)["bruto"] for s in antes)
            aj = float(p["valor_app"]) / est if est else 1.0
            subs = [dict(s, _ajuste=aj) if s in antes else s for s in subs]
        rs = [r for r in (projetar(s, alvo, prem) for s in subs) if r]
        if not rs:
            return None
        tot = {k: sum(r[k] for r in rs) for k in ("bruto", "iof", "ir", "liquido", "ganho_liq", "aplicado")}
        tot["vencido"] = any(r["vencido"] for r in rs)
        tot["n_aportes"] = len(rs)
        return tot
    ap = para_data(p["data_aplicacao"])
    venc = para_data(p["vencimento"])
    if alvo < ap or ap >= venc:
        return None
    fim = min(alvo, venc)
    if p.get("valor_app"):
        base_v, base_d = float(p["valor_app"]), para_data(p["data_app"])
    else:
        base_v, base_d = float(p["valor"]), ap
    f = fator(p["indexador"], float(p["taxa"]), base_d, fim, prem)
    if p.get("origem") == "Tesouro" and prem.get("custodia", 0) > 0:
        f *= (1 - prem["custodia"] / 100) ** ((fim - base_d).days / 365.0)
    bruto = base_v * f * p.get("_ajuste", 1.0)
    ganho = bruto - float(p["valor"])
    dias = (fim - ap).days
    iof = ganho * IOF[dias - 1] / 100 if (ganho > 0 and 0 < dias < 30) else 0.0
    ir = 0.0 if p.get("isento") else max(ganho - iof, 0) * aliquota_ir(dias)
    return {"bruto": bruto, "iof": iof, "ir": ir, "liquido": bruto - iof - ir,
            "ganho_liq": bruto - iof - ir - float(p["valor"]), "vencido": alvo > venc,
            "aplicado": float(p["valor"]), "n_aportes": 1}


# ================================================================= coleta de dados
def baixar(url, timeout=40):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def decodificar(raw):
    for enc in ("utf-8-sig", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            pass
    return raw.decode("latin-1", errors="replace")


def idx_tesouro(nome):
    n = sem_acento(nome).lower()
    if "selic" in n:
        return "SELIC"
    if "igp" in n:
        return "IGPM"
    if "ipca" in n or "renda+" in n or "educa+" in n:
        return "IPCA"
    if "prefixado" in n:
        return "PRE"
    return None


def produto(origem, nome, venc, idx, taxa, pu=None, minimo=None, isento=False, codigo=None):
    venc = para_data(venc)
    return {"id": f"{origem}|{nome}|{venc.isoformat()}", "origem": origem, "nome": nome,
            "codigo": codigo or "", "vencimento": venc.isoformat(), "indexador": idx,
            "taxa": round(float(taxa), 4), "pu": pu, "minimo": minimo, "isento": isento}


def nome_tesouro(nome, venc):
    nome = re.sub(r"\s+\d{4}$", "", nome.strip())
    return f"{nome} {para_data(venc).year}"


def tesouro_site():
    js = json.loads(decodificar(baixar(URL_TD_JSON, 25)))
    resp = js["response"]
    out = []
    for it in resp["TrsrBdTradgList"]:
        b = it["TrsrBd"]
        taxa = b.get("anulInvstmtRate") or 0
        idx = idx_tesouro(b.get("nm", ""))
        if not taxa or not idx:
            continue
        venc = b["mtrtyDt"][:10]
        out.append(produto("Tesouro", nome_tesouro(b["nm"], venc), venc, idx, taxa,
                           pu=b.get("untrInvstmtVal"), minimo=b.get("minInvstmtAmt")))
    data_ref = (resp.get("TrsrBondMkt") or {}).get("qtnDtTm", "")[:10] or date.today().isoformat()
    if not out:
        raise RuntimeError("site sem titulos")
    return out, data_ref, "site do Tesouro Direto"


def tesouro_csv():
    txt = decodificar(baixar(URL_TD_CSV, 300))
    rd = csv.reader(io.StringIO(txt), delimiter=";")
    cab = [sem_acento(h).lower().strip() for h in next(rd)]

    def col(*chaves):
        for i, h in enumerate(cab):
            if all(c in h for c in chaves):
                return i
        raise KeyError(chaves)

    i_tipo, i_venc, i_base = col("tipo"), col("vencimento"), col("data base")
    i_tx, i_pu = col("taxa compra"), col("pu compra")
    ultimo = {}
    for row in rd:
        try:
            base = para_data(row[i_base])
            chave = (row[i_tipo].strip(), row[i_venc].strip())
        except (ValueError, IndexError):
            continue
        if chave not in ultimo or base > ultimo[chave][0]:
            ultimo[chave] = (base, row)
    if not ultimo:
        raise RuntimeError("CSV vazio")
    data_max = max(v[0] for v in ultimo.values())
    out = []
    for (tipo, venc), (base, row) in ultimo.items():
        if base != data_max:
            continue
        try:
            taxa = num(row[i_tx])
        except ValueError:
            continue
        idx = idx_tesouro(tipo)
        if taxa <= 0 or not idx:
            continue
        try:
            pu = num(row[i_pu])
        except ValueError:
            pu = None
        out.append(produto("Tesouro", nome_tesouro(tipo, venc), venc, idx, taxa, pu=pu))
    return out, data_max.isoformat(), "Tesouro Transparente (fechamento)"


def idx_debenture(ind):
    s = sem_acento(ind).lower().replace(" ", "")
    if "%" in s and "di" in s and "+" not in s:
        return "CDI_PCT"
    if "di+" in s or ("di" in s and "+" in s):
        return "CDI_SPREAD"
    if "ipca" in s:
        return "IPCA"
    if "igp" in s:
        return "IGPM"
    if "pre" in s:
        return "PRE"
    return None


def ler_anbima(txt):
    out, cab = [], None
    pos_padrao = {"cod": 0, "nome": 1, "venc": 2, "ind": 3, "tx": 6, "pu": 10}
    for linha in txt.splitlines():
        if "@" not in linha:
            continue
        cols = [c.strip() for c in linha.split("@")]
        norm = [sem_acento(c).lower() for c in cols]
        if norm[0].startswith("codigo"):
            cab = dict(pos_padrao)
            for i, h in enumerate(norm):
                if h.startswith("nome"):
                    cab["nome"] = i
                elif "venc" in h:
                    cab["venc"] = i
                elif h.startswith("indice") or "correcao" in h:
                    cab["ind"] = i
                elif "indicativa" in h and "taxa" in h:
                    cab["tx"] = i
                elif h == "pu":
                    cab["pu"] = i
            continue
        c = cab or pos_padrao
        try:
            venc = para_data(cols[c["venc"]])
            taxa = num(cols[c["tx"]])
        except (ValueError, IndexError):
            continue
        idx = idx_debenture(cols[c["ind"]])
        if not idx:
            continue
        try:
            pu = num(cols[c["pu"]])
        except (ValueError, IndexError):
            pu = None
        cod = cols[c["cod"]]
        out.append(produto("Debênture", f"{cod} - {cols[c['nome']].title()}", venc, idx, taxa,
                           pu=pu, codigo=cod))
    return out


def debentures():
    hoje = date.today()
    for k in range(10):
        d = hoje - timedelta(days=k)
        if d.weekday() >= 5:
            continue
        for url in URL_ANBIMA:
            try:
                raw = baixar(url.format(d.strftime("%y%m%d")), 30)
            except Exception:
                continue
            prods = ler_anbima(decodificar(raw))
            if prods:
                return prods, d.isoformat()
    raise RuntimeError("arquivo da ANBIMA nao encontrado nos ultimos dias")


def premissas_bc():
    out = {}
    for chave, cod in SGS.items():
        js = json.loads(decodificar(baixar(URL_SGS.format(cod), 20)))
        out[chave] = round(num(js[-1]["valor"]), 2)
    out["igpm"] = out["ipca"]
    return out


def atualizar_mercado(antigo, so_tesouro=False):
    """Baixa tudo (ou so o Tesouro); o que falhar mantem o que ja estava salvo."""
    novo, erros = dict(antigo), []
    try:
        try:
            tes, data_ref, fonte = tesouro_site()
        except Exception:
            tes, data_ref, fonte = tesouro_csv()
        novo.update(tesouro=tes, data_tesouro=data_ref, fonte_tesouro=fonte)
    except Exception as e:
        erros.append(f"Tesouro: {e}")
    if so_tesouro:
        if not erros:
            novo["hora_atualizacao"] = datetime.now().strftime("%H:%M")
        return novo, erros
    try:
        deb, data_ref = debentures()
        novo.update(debentures=deb, data_debentures=data_ref)
    except Exception as e:
        erros.append(f"Debêntures: {e}")
    try:
        novo["premissas_bc"] = premissas_bc()
        novo["data_bc"] = date.today().isoformat()
    except Exception as e:
        erros.append(f"Banco Central: {e}")
    if len(erros) < 3:
        novo["atualizado_em"] = date.today().isoformat()
        novo["hora_atualizacao"] = datetime.now().strftime("%H:%M")
    return novo, erros


AUTO_MINUTOS = 15  # de quanto em quanto tempo o app confere as cotacoes sozinho


def mercado_aberto():
    """Tesouro Direto negocia em dias uteis, 9h30-18h de Brasilia (UTC-3)."""
    agora = datetime.utcnow() - timedelta(hours=3)
    d = agora.date()
    if dias_uteis(d, d + timedelta(days=1)) == 0:
        return False
    return (9, 30) <= (agora.hour, agora.minute) <= (18, 15)


# ================================================================= interface
COR = {"fundo": "#0f172a", "painel": "#1e293b", "linha": "#334155", "texto": "#e2e8f0",
       "fraco": "#94a3b8", "ciano": "#22d3ee", "verde": "#34d399", "amarelo": "#fbbf24",
       "rosa": "#f472b6", "roxo": "#a78bfa", "vermelho": "#f87171"}
FONTE = "Segoe UI"


def botao(pai, texto, cor, cmd, **kw):
    b = tk.Button(pai, text=texto, command=cmd, bg=cor, fg="#0f172a", activebackground=COR["texto"],
                  relief="flat", bd=0, font=(FONTE, 10, "bold"), padx=12, pady=6, cursor="hand2", **kw)
    b.bind("<Enter>", lambda e: b.configure(bg=COR["texto"]))
    b.bind("<Leave>", lambda e: b.configure(bg=cor))
    return b


def rotulo(pai, texto="", tam=10, cor=None, negrito=False, bg=None, **kw):
    return tk.Label(pai, text=texto, bg=bg or COR["painel"], fg=cor or COR["texto"],
                    font=(FONTE, tam, "bold" if negrito else "normal"), **kw)


def campo(pai, largura=14, valor=""):
    e = tk.Entry(pai, width=largura, bg=COR["linha"], fg=COR["texto"], insertbackground=COR["texto"],
                 relief="flat", font=(FONTE, 10))
    e.insert(0, valor)
    return e


def tabela(pai, colunas, larguras, altura=12):
    quadro = tk.Frame(pai, bg=COR["painel"])
    tv = ttk.Treeview(quadro, columns=colunas, show="headings", height=altura)
    for c, w in zip(colunas, larguras):
        tv.heading(c, text=c)
        tv.column(c, width=w, anchor="w" if w > 120 else "center")
    sb = ttk.Scrollbar(quadro, orient="vertical", command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    tv.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")
    tv.tag_configure("par", background="#243244")
    return quadro, tv


class App:
    def __init__(self, root):
        self.root = root
        root.title("Bola de Neve - Renda Fixa")
        root.geometry("1280x800")
        root.minsize(1100, 680)
        root.configure(bg=COR["fundo"])
        try:
            self.icone = tk.PhotoImage(file=recurso("icon.png"))
            root.iconphoto(True, self.icone)
        except Exception:
            pass
        self.mercado = ler_json(F_MERCADO, {})
        self.cart = ler_json(F_CARTEIRA, {})
        for k in ("posicoes", "simulacoes", "meus_produtos"):
            self.cart.setdefault(k, [])
        self.cart.setdefault("premissas", {})
        self.produtos = []
        self.sel = None
        self.ultimo_sim = None
        self._estilo()
        self._montar()
        self.recarregar_produtos()
        self.atualizar_bola()
        self.auto_atualizar()

    # ---------------------------------------------------------- base
    def _estilo(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("Treeview", background=COR["painel"], fieldbackground=COR["painel"],
                     foreground=COR["texto"], rowheight=26, font=(FONTE, 9), borderwidth=0)
        st.configure("Treeview.Heading", background=COR["linha"], foreground=COR["texto"],
                     font=(FONTE, 9, "bold"), relief="flat")
        st.map("Treeview", background=[("selected", "#0e7490")])
        st.configure("TNotebook", background=COR["fundo"], borderwidth=0)
        st.configure("TNotebook.Tab", background=COR["linha"], foreground=COR["texto"],
                     padding=(18, 8), font=(FONTE, 11, "bold"))
        st.map("TNotebook.Tab", background=[("selected", COR["ciano"])],
               foreground=[("selected", "#0f172a")])
        st.configure("TCombobox", fieldbackground=COR["linha"], background=COR["linha"],
                     foreground=COR["texto"], arrowcolor=COR["texto"])
        st.map("TCombobox", fieldbackground=[("readonly", COR["linha"])],
               foreground=[("readonly", COR["texto"])], selectbackground=[("readonly", COR["linha"])],
               selectforeground=[("readonly", COR["texto"])])
        st.configure("Vertical.TScrollbar", background=COR["linha"], troughcolor=COR["painel"])

    def premissas(self):
        p = dict(PREMISSAS_PADRAO)
        p.update(self.mercado.get("premissas_bc", {}))
        p.update(self.cart.get("premissas", {}))
        return p

    def salvar(self):
        gravar_json(F_CARTEIRA, self.cart)

    def _montar(self):
        topo = tk.Frame(self.root, bg=COR["fundo"])
        topo.pack(fill="x", padx=16, pady=(12, 4))
        rotulo(topo, "⛄ Bola de Neve", 20, COR["ciano"], True, bg=COR["fundo"]).pack(side="left")
        botao(topo, "⚙ Premissas", COR["roxo"], self.janela_premissas).pack(side="right", padx=4)
        self.bt_atualizar = botao(topo, "🔄 Atualizar dados", COR["verde"], self.atualizar)
        self.bt_atualizar.pack(side="right", padx=4)
        self.lb_status = rotulo(self.root, "", 9, COR["fraco"], bg=COR["fundo"], anchor="w")
        self.lb_status.pack(fill="x", padx=18)

        nb = ttk.Notebook(self.root)
        nb.pack(fill="both", expand=True, padx=12, pady=10)
        self.aba_titulos = tk.Frame(nb, bg=COR["fundo"])
        self.aba_bola = tk.Frame(nb, bg=COR["fundo"])
        nb.add(self.aba_titulos, text="📋 Títulos e simulador")
        nb.add(self.aba_bola, text="⛄ Minha bola de neve")
        self._montar_titulos()
        self._montar_bola()

    # ---------------------------------------------------------- aba 1
    def _montar_titulos(self):
        esq = tk.Frame(self.aba_titulos, bg=COR["painel"])
        esq.pack(side="left", fill="both", expand=True, padx=(0, 8))
        filtro = tk.Frame(esq, bg=COR["painel"])
        filtro.pack(fill="x", padx=10, pady=8)
        rotulo(filtro, "🔎").pack(side="left")
        self.e_busca = campo(filtro, 28)
        self.e_busca.pack(side="left", padx=6)
        self.e_busca.bind("<KeyRelease>", lambda e: self.preencher_tabela())
        self.cb_origem = ttk.Combobox(filtro, values=["Todos", "Tesouro", "Debênture", "Bancos"],
                                      state="readonly", width=12)
        self.cb_origem.set("Todos")
        self.cb_origem.pack(side="left", padx=6)
        self.cb_origem.bind("<<ComboboxSelected>>", lambda e: self.preencher_tabela())
        self.cb_idx = ttk.Combobox(filtro, values=["Todos"] + list(IDX_NOME.values()),
                                   state="readonly", width=12)
        self.cb_idx.set("Todos")
        self.cb_idx.pack(side="left", padx=6)
        self.cb_idx.bind("<<ComboboxSelected>>", lambda e: self.preencher_tabela())
        botao(filtro, "➕ Cadastrar LCI/LCA/CDB/Caixinha", COR["amarelo"], self.janela_lci).pack(side="right")

        q, self.tv = tabela(esq, ("Origem", "Título", "Vencimento", "Taxa", "PU (R$)"),
                            (85, 330, 95, 150, 100), 20)
        q.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        self.tv.bind("<<TreeviewSelect>>", self.ao_selecionar)
        for c in ("Origem", "Título", "Vencimento", "Taxa"):
            self.tv.heading(c, command=lambda c=c: self.ordenar(c))
        self.ordem = ("Vencimento", False)

        # simulador
        dir_ = tk.Frame(self.aba_titulos, bg=COR["painel"], width=400)
        dir_.pack(side="right", fill="y")
        dir_.pack_propagate(False)
        rotulo(dir_, "🧮 Simulador", 15, COR["amarelo"], True).pack(anchor="w", padx=14, pady=(12, 2))
        self.lb_sel = rotulo(dir_, "Escolha um título na tabela", 10, COR["fraco"], wraplength=370,
                             justify="left")
        self.lb_sel.pack(anchor="w", padx=14, pady=(0, 8))
        form = tk.Frame(dir_, bg=COR["painel"])
        form.pack(fill="x", padx=14)
        hoje = br_data(date.today())
        linhas = [("Valor (R$)", "e_valor", "1000,00"), ("Data da aplicação", "e_ap", hoje),
                  ("Repetir todo mês por (meses)", "e_meses", "1"),
                  ("Simular até (data)", "e_alvo", ""), ("Taxa contratada (%)", "e_taxa", "")]
        for i, (txt, nome, val) in enumerate(linhas):
            rotulo(form, txt).grid(row=i, column=0, sticky="w", pady=4)
            e = campo(form, 16, val)
            e.grid(row=i, column=1, sticky="e", pady=4, padx=(10, 0))
            setattr(self, nome, e)
        form.columnconfigure(1, weight=1)
        self.v_isento = tk.BooleanVar(value=False)
        self.v_ja_tenho = tk.BooleanVar(value=False)
        tk.Checkbutton(dir_, text="Isento de IR", variable=self.v_isento, bg=COR["painel"],
                       fg=COR["texto"], selectcolor=COR["linha"], activebackground=COR["painel"],
                       font=(FONTE, 10)).pack(anchor="w", padx=10, pady=(6, 0))
        tk.Checkbutton(dir_, text="✅ Já tenho esse investimento (salvar na carteira\n     a partir da data da aplicação)",
                       variable=self.v_ja_tenho, bg=COR["painel"], fg=COR["verde"], justify="left",
                       selectcolor=COR["linha"], activebackground=COR["painel"],
                       font=(FONTE, 10, "bold")).pack(anchor="w", padx=10, pady=(2, 8))
        botao(dir_, "🧮 SIMULAR", COR["ciano"], self.simular).pack(fill="x", padx=14, pady=4)
        self.lb_res = rotulo(dir_, "", 10, justify="left", anchor="w")
        self.lb_res.pack(fill="x", padx=14, pady=8)
        self.barra_sim = tk.Canvas(dir_, height=22, bg=COR["painel"], highlightthickness=0)
        self.barra_sim.pack(fill="x", padx=14)
        self.bt_somar = botao(dir_, "➕ Somar na bola de neve como novo investimento", COR["rosa"],
                              self.somar_simulacao)

    def recarregar_produtos(self):
        meus = []
        for m in self.cart["meus_produtos"]:
            meus.append(dict(m, isento=m["origem"] in ("LCI", "LCA")))
        self.produtos = self.mercado.get("tesouro", []) + self.mercado.get("debentures", []) + meus
        self.preencher_tabela()
        if self.sel:
            for iid, p in self.mapa.items():
                if p["id"] == self.sel["id"]:
                    self.tv.selection_set(iid)
                    self.tv.see(iid)
                    self.sel = p
                    break
        self.mostrar_status()

    def mostrar_status(self, extra=""):
        m, p = self.mercado, self.premissas()
        partes = []
        if m.get("tesouro"):
            partes.append(f"Tesouro: {len(m['tesouro'])} títulos ({br_data(m['data_tesouro'])}, "
                          f"{m.get('fonte_tesouro', '')})")
        if m.get("debentures"):
            partes.append(f"Debêntures ANBIMA: {len(m['debentures'])} ({br_data(m['data_debentures'])})")
        partes.append(f"Selic {pct(p['selic'])} · CDI {pct(p['cdi'])} · IPCA {pct(p['ipca'])}")
        if m.get("hora_atualizacao"):
            partes.append(f"🔄 atualizado às {m['hora_atualizacao']} (sozinho a cada {AUTO_MINUTOS} min)")
        self.lb_status.configure(text="   |   ".join(partes) + (f"   {extra}" if extra else ""))

    def preencher_tabela(self):
        busca = sem_acento(self.e_busca.get()).lower()
        origem = self.cb_origem.get()
        idx_f = self.cb_idx.get()
        col, rev = self.ordem
        chave = {"Origem": lambda p: p["origem"], "Título": lambda p: p["nome"],
                 "Vencimento": lambda p: p["vencimento"],
                 "Taxa": lambda p: (p["indexador"], p["taxa"])}[col]
        self.tv.delete(*self.tv.get_children())
        self.mapa = {}
        n = 0
        for p in sorted(self.produtos, key=chave, reverse=rev):
            if origem == "Bancos" and p["origem"] not in ("LCI", "LCA", "CDB", "Caixinha"):
                continue
            if origem not in ("Todos", "Bancos") and p["origem"] != origem:
                continue
            if idx_f != "Todos" and IDX_NOME[p["indexador"]] != idx_f:
                continue
            if busca and busca not in sem_acento(p["nome"]).lower():
                continue
            iid = f"p{n}"
            self.mapa[iid] = p
            pu = brl(p["pu"]).replace("R$ ", "") if p.get("pu") else "-"
            self.tv.insert("", "end", iid=iid, tags=("par",) if n % 2 else (),
                           values=(p["origem"], p["nome"], txt_venc(p["vencimento"]),
                                   txt_taxa(p["indexador"], p["taxa"]), pu))
            n += 1

    def ordenar(self, col):
        c, rev = self.ordem
        self.ordem = (col, not rev if c == col else False)
        self.preencher_tabela()

    def ao_selecionar(self, _=None):
        s = self.tv.selection()
        if not s:
            return
        p = self.mapa[s[0]]
        if self.sel and p["id"] == self.sel["id"]:
            self.sel = p  # mesma linha (ex.: tabela recarregada): nao mexe no que voce digitou
            return
        self.sel = p
        info = f"{p['nome']}\n{txt_taxa(p['indexador'], p['taxa'])} · vence {txt_venc(p['vencimento'])}"
        if p.get("minimo"):
            info += f" · mínimo {brl(p['minimo'])}"
        self.lb_sel.configure(text=info, fg=COR["texto"])
        alvo_pad = br_data(date.today() + timedelta(days=365)) if diaria(p["vencimento"]) else br_data(p["vencimento"])
        for e, v in ((self.e_alvo, alvo_pad), (self.e_taxa, f"{p['taxa']:.2f}".replace(".", ","))):
            e.delete(0, "end")
            e.insert(0, v)
        self.v_isento.set(bool(p.get("isento")))

    def simular(self):
        if not self.sel:
            messagebox.showinfo("Simulador", "Escolha um título na tabela primeiro.")
            return
        try:
            valor = num(self.e_valor.get())
            ap = para_data(self.e_ap.get())
            alvo = para_data(self.e_alvo.get() or self.sel["vencimento"])
            taxa = num(self.e_taxa.get())
            meses = int(num(self.e_meses.get() or 1))
            if meses < 1:
                raise ValueError("meses tem que ser 1 ou mais")
        except ValueError as e:
            messagebox.showerror("Simulador", f"Confira os campos: {e}")
            return
        pos = {"id": uuid.uuid4().hex[:10], "origem": self.sel["origem"], "nome": self.sel["nome"],
               "vencimento": self.sel["vencimento"], "indexador": self.sel["indexador"],
               "taxa": taxa, "valor": valor, "data_aplicacao": ap.isoformat(),
               "isento": self.v_isento.get(), "valor_app": None, "data_app": None, "meses": meses}
        r = projetar(pos, alvo, self.premissas())
        if r is None:
            messagebox.showerror("Simulador", "A data final é anterior à data da aplicação.")
            return
        rent = r["ganho_liq"] / r["aplicado"] * 100
        txt = (f"Em {br_data(min(alvo, para_data(pos['vencimento'])))}"
               f"{'  (no vencimento)' if r['vencido'] or alvo == para_data(pos['vencimento']) else ''}\n"
               + (f"Aplicado: {r['n_aportes']} × {brl(valor)} = {brl(r['aplicado'])}\n"
                  if meses > 1 else "") +
               f"Bruto:  {brl(r['bruto'])}\n"
               f"IR:  {brl(r['ir'])}" + (f"   IOF: {brl(r['iof'])}" if r["iof"] else "") + "\n"
               f"Líquido:  {brl(r['liquido'])}\n"
               f"Rendimento líquido:  {brl(r['ganho_liq'])}  (+{pct(rent)})")
        self.lb_res.configure(text=txt, font=(FONTE, 11))
        self.desenhar_barra(self.barra_sim, r["aplicado"], max(r["ganho_liq"], 0))
        self.bt_somar.pack_forget()
        if self.v_ja_tenho.get():
            self.cart["posicoes"].append(pos)
            self.salvar()
            self.atualizar_bola()
            self.v_ja_tenho.set(False)
            messagebox.showinfo("Carteira", f"Salvo na sua carteira:\n{pos['nome']}\n"
                                            f"{txt_valor(pos)} a partir de {br_data(ap)}.")
        else:
            self.ultimo_sim = pos
            self.bt_somar.pack(fill="x", padx=14, pady=6)

    def somar_simulacao(self):
        if self.ultimo_sim:
            self.cart["simulacoes"].append(self.ultimo_sim)
            self.ultimo_sim = None
            self.salvar()
            self.atualizar_bola()
            self.bt_somar.pack_forget()
            messagebox.showinfo("Bola de neve", "Novo investimento somado na aba ⛄ Minha bola de neve.")

    def desenhar_barra(self, cv, aplicado, ganho):
        if not getattr(cv, "_ligado", False):
            cv._ligado = True
            cv.bind("<Configure>", lambda e: self.desenhar_barra(cv, *cv._valores))
        cv._valores = (aplicado, ganho)
        cv.update_idletasks()
        w, h = max(cv.winfo_width(), 300), 22
        cv.delete("all")
        tot = aplicado + ganho
        if tot <= 0:
            return
        xa = int(w * aplicado / tot)
        cv.create_rectangle(0, 0, xa, h, fill=COR["ciano"], width=0)
        cv.create_rectangle(xa, 0, w, h, fill=COR["verde"], width=0)
        cv.create_text(6, h / 2, text="aplicado", anchor="w", font=(FONTE, 8, "bold"), fill="#0f172a")
        if w - xa > 60:
            cv.create_text(w - 6, h / 2, text="rendimento", anchor="e", font=(FONTE, 8, "bold"),
                           fill="#0f172a")

    # ---------------------------------------------------------- aba 2
    def _montar_bola(self):
        topo = tk.Frame(self.aba_bola, bg=COR["painel"])
        topo.pack(fill="x", pady=(0, 8))
        rotulo(topo, "Projetar até:", 11, negrito=True).pack(side="left", padx=(14, 6), pady=10)
        self.e_alvo_bola = campo(topo, 12, br_data(date(date.today().year + 5, 12, 31)))
        self.e_alvo_bola.pack(side="left")
        botao(topo, "⛄ Calcular", COR["ciano"], self.atualizar_bola).pack(side="left", padx=8)
        self.lb_cards = tk.Frame(topo, bg=COR["painel"])
        self.lb_cards.pack(side="right", padx=10)
        self.cards = {}
        for chave, titulo, cor in (("hoje", "Tenho hoje", COR["ciano"]),
                                   ("cart", "Carteira na data", COR["verde"]),
                                   ("novos", "+ Novos investimentos", COR["rosa"]),
                                   ("total", "TOTAL na data", COR["amarelo"])):
            f = tk.Frame(self.lb_cards, bg=COR["linha"])
            f.pack(side="left", padx=4, pady=6)
            rotulo(f, titulo, 8, COR["fraco"], bg=COR["linha"]).pack(anchor="w", padx=10, pady=(4, 0))
            lb = rotulo(f, "R$ 0,00", 13, cor, True, bg=COR["linha"])
            lb.pack(anchor="w", padx=10, pady=(0, 6))
            self.cards[chave] = lb

        meio = tk.Frame(self.aba_bola, bg=COR["fundo"])
        meio.pack(fill="both", expand=True)
        esq = tk.Frame(meio, bg=COR["painel"])
        esq.pack(side="left", fill="both", expand=True, padx=(0, 8))

        cab = tk.Frame(esq, bg=COR["painel"])
        cab.pack(fill="x", padx=10, pady=(8, 2))
        rotulo(cab, "✅ Minha carteira (já investido)", 11, COR["verde"], True).pack(side="left")
        botao(cab, "🗑", COR["vermelho"], lambda: self.remover("posicoes", self.tv_cart)).pack(side="right")
        botao(cab, "📱 Informar valor do app", COR["ciano"], self.valor_app).pack(side="right", padx=6)
        q, self.tv_cart = tabela(esq, ("Título", "Aplicado em", "Aplicado", "Taxa", "Valor no app",
                                       "Hoje (líq.)", "Na data (líq.)"),
                                 (200, 85, 95, 125, 110, 105, 110), 8)
        q.pack(fill="both", expand=True, padx=10)

        cab2 = tk.Frame(esq, bg=COR["painel"])
        cab2.pack(fill="x", padx=10, pady=(10, 2))
        rotulo(cab2, "➕ Novos investimentos (simulados)", 11, COR["rosa"], True).pack(side="left")
        botao(cab2, "🗑", COR["vermelho"], lambda: self.remover("simulacoes", self.tv_sim)).pack(side="right")
        q2, self.tv_sim = tabela(esq, ("Título", "Aplica em", "Valor", "Taxa", "Na data (líq.)"),
                                 (230, 90, 110, 140, 120), 6)
        q2.pack(fill="both", expand=True, padx=10, pady=(0, 10))

        dir_ = tk.Frame(meio, bg=COR["painel"], width=470)
        dir_.pack(side="right", fill="both")
        dir_.pack_propagate(False)
        rotulo(dir_, "📈 Crescimento da bola de neve (líquido)", 11, COR["amarelo"], True).pack(
            anchor="w", padx=12, pady=(10, 0))
        self.grafico = tk.Canvas(dir_, bg=COR["painel"], highlightthickness=0)
        self.grafico.pack(fill="both", expand=True, padx=8, pady=8)
        self.grafico.bind("<Configure>", lambda e: self.desenhar_grafico())
        self.barra_bola = tk.Canvas(dir_, height=22, bg=COR["painel"], highlightthickness=0)
        self.barra_bola.pack(fill="x", padx=12, pady=(0, 12))

    def alvo_bola(self):
        try:
            return para_data(self.e_alvo_bola.get())
        except ValueError:
            messagebox.showerror("Data", "Use a data no formato dd/mm/aaaa.")
            return None

    def atualizar_bola(self):
        alvo = self.alvo_bola()
        if not alvo:
            return
        prem, hoje = self.premissas(), date.today()
        tot = {"hoje": 0.0, "cart": 0.0, "novos": 0.0}
        aplicado = 0.0
        self.tv_cart.delete(*self.tv_cart.get_children())
        for i, p in enumerate(self.cart["posicoes"]):
            rh, ra = projetar(p, hoje, prem), projetar(p, alvo, prem)
            vh = rh["liquido"] if rh else 0.0
            va = ra["liquido"] if ra else 0.0
            tot["hoje"] += vh
            tot["cart"] += va
            if ra:
                aplicado += ra["aplicado"]
            app = f"{brl(float(p['valor_app']))} ({br_data(p['data_app'])})" if p.get("valor_app") else "-"
            self.tv_cart.insert("", "end", iid=p["id"], tags=("par",) if i % 2 else (),
                                values=(p["nome"], br_data(p["data_aplicacao"]), txt_valor(p),
                                        txt_taxa(p["indexador"], p["taxa"]), app, brl(vh),
                                        brl(va) + (" ✔venc." if ra and ra["vencido"] else "")))
        self.tv_sim.delete(*self.tv_sim.get_children())
        for i, p in enumerate(self.cart["simulacoes"]):
            ra = projetar(p, alvo, prem)
            va = ra["liquido"] if ra else 0.0
            tot["novos"] += va
            if ra:
                aplicado += ra["aplicado"]
            self.tv_sim.insert("", "end", iid=p["id"], tags=("par",) if i % 2 else (),
                               values=(p["nome"], br_data(p["data_aplicacao"]), txt_valor(p),
                                       txt_taxa(p["indexador"], p["taxa"]),
                                       brl(va) if ra else "ainda não aplicado"))
        total = tot["cart"] + tot["novos"]
        for k in ("hoje", "cart", "novos"):
            self.cards[k].configure(text=brl(tot[k]))
        self.cards["total"].configure(text=brl(total))
        self.desenhar_grafico()
        self.desenhar_barra(self.barra_bola, aplicado, max(total - aplicado, 0))

    def serie(self, lista, datas, prem):
        out = []
        for d in datas:
            s = 0.0
            for p in lista:
                r = projetar(p, d, prem)
                if r:
                    s += r["liquido"]
            out.append(s)
        return out

    def desenhar_grafico(self):
        cv = self.grafico
        cv.delete("all")
        alvo = self.alvo_bola() if self.e_alvo_bola.get() else None
        todos = self.cart["posicoes"] + self.cart["simulacoes"]
        w, h = cv.winfo_width(), cv.winfo_height()
        if not alvo or not todos or w < 50:
            cv.create_text(w / 2, h / 2, text="Salve investimentos na carteira ou some\nsimulações para ver a bola crescer ⛄",
                           fill=COR["fraco"], font=(FONTE, 11), justify="center")
            return
        ini = min(para_data(p["data_aplicacao"]) for p in todos)
        if alvo <= ini:
            return
        n = 120
        passo = (alvo - ini).days / n
        datas = [ini + timedelta(days=round(i * passo)) for i in range(n + 1)]
        prem = self.premissas()
        s_cart = self.serie(self.cart["posicoes"], datas, prem)
        s_novo = self.serie(self.cart["simulacoes"], datas, prem)
        s_tot = [a + b for a, b in zip(s_cart, s_novo)]
        vmax = max(s_tot) or 1
        ml, mr, mt, mb = 70, 14, 14, 30
        gw, gh = w - ml - mr, h - mt - mb

        def xy(i, v):
            return ml + gw * i / n, mt + gh * (1 - v / vmax)

        for k in range(5):
            y = mt + gh * k / 4
            cv.create_line(ml, y, ml + gw, y, fill=COR["linha"])
            cv.create_text(ml - 6, y, text=brl_curto(vmax * (1 - k / 4)), anchor="e",
                           fill=COR["fraco"], font=(FONTE, 8))
        base = mt + gh
        pts_tot = [c for i, v in enumerate(s_tot) for c in xy(i, v)]
        pts_cart = [c for i, v in enumerate(s_cart) for c in xy(i, v)]
        cv.create_polygon(ml, base, *pts_tot, ml + gw, base, fill="#5b2149", outline="")
        cv.create_polygon(ml, base, *pts_cart, ml + gw, base, fill="#134e4a", outline="")
        cv.create_line(*pts_tot, fill=COR["rosa"], width=2)
        cv.create_line(*pts_cart, fill=COR["verde"], width=2)
        hoje = date.today()
        if ini < hoje < alvo:
            xh = ml + gw * (hoje - ini).days / (alvo - ini).days
            cv.create_line(xh, mt, xh, base, fill=COR["ciano"], dash=(3, 3))
            cv.create_text(xh + 4, mt + 4, text="hoje", anchor="nw", fill=COR["ciano"], font=(FONTE, 8))
        cv.create_text(ml, base + 14, text=br_data(ini), anchor="w", fill=COR["fraco"], font=(FONTE, 8))
        cv.create_text(ml + gw, base + 14, text=br_data(alvo), anchor="e", fill=COR["fraco"], font=(FONTE, 8))
        cv.create_text(ml + gw / 2, base + 14, text="■ carteira   ■ + novos", fill=COR["texto"],
                       font=(FONTE, 8))

    def remover(self, lista, tv):
        ids = set(tv.selection())
        if not ids:
            messagebox.showinfo("Remover", "Selecione uma linha primeiro.")
            return
        if not messagebox.askyesno("Remover", f"Remover {len(ids)} item(ns)?"):
            return
        self.cart[lista] = [p for p in self.cart[lista] if p["id"] not in ids]
        self.salvar()
        self.atualizar_bola()

    def valor_app(self):
        s = self.tv_cart.selection()
        if not s:
            messagebox.showinfo("Valor do app", "Selecione um investimento da carteira.")
            return
        p = next(x for x in self.cart["posicoes"] if x["id"] == s[0])
        top = self.dialogo("📱 Valor que aparece no app")
        rotulo(top, p["nome"], 10, COR["fraco"]).grid(row=0, column=0, columnspan=2, sticky="w", padx=14, pady=8)
        rotulo(top, "Valor bruto no app (R$)").grid(row=1, column=0, sticky="w", padx=14, pady=4)
        e_v = campo(top, 16, f"{float(p['valor_app']):.2f}".replace(".", ",") if p.get("valor_app") else "")
        e_v.grid(row=1, column=1, padx=14)
        rotulo(top, "Data desse valor").grid(row=2, column=0, sticky="w", padx=14, pady=4)
        e_d = campo(top, 16, br_data(date.today()))
        e_d.grid(row=2, column=1, padx=14)

        def ok():
            try:
                txt = e_v.get().strip()
                if txt:
                    p["valor_app"] = num(txt)
                    p["data_app"] = para_data(e_d.get()).isoformat()
                else:
                    p["valor_app"], p["data_app"] = None, None
            except ValueError as e:
                messagebox.showerror("Valor do app", str(e), parent=top)
                return
            self.salvar()
            self.atualizar_bola()
            top.destroy()

        botao(top, "Salvar", COR["verde"], ok).grid(row=3, column=0, columnspan=2, pady=12)
        rotulo(top, "Deixe o valor vazio para voltar a usar só o valor aplicado.", 8, COR["fraco"]).grid(
            row=4, column=0, columnspan=2, padx=14, pady=(0, 10))

    # ---------------------------------------------------------- janelas
    def dialogo(self, titulo):
        top = tk.Toplevel(self.root, bg=COR["painel"])
        top.title(titulo)
        top.transient(self.root)
        top.grab_set()
        top.resizable(False, False)
        return top

    def janela_lci(self):
        top = self.dialogo("Cadastrar LCI/LCA/CDB/Caixinha")
        rotulo(top, "Produtos de banco não têm cotação pública: cadastre a oferta que você viu.\nCaixinha/liquidez diária: deixe o vencimento vazio. LCI/LCA são isentas de IR; CDB e caixinha pagam IR.", 9,
               COR["fraco"]).grid(row=0, column=0, columnspan=2, padx=14, pady=8, sticky="w")
        cb_tipo = ttk.Combobox(top, values=["LCI", "LCA", "CDB", "Caixinha"], state="readonly", width=14)
        cb_tipo.set("LCA")
        e_nome = campo(top, 24, "")
        e_venc = campo(top, 16, br_data(date.today() + timedelta(days=730)))
        cb_idx = ttk.Combobox(top, values=["% do CDI", "Prefixado", "IPCA +"], state="readonly", width=14)
        cb_idx.set("% do CDI")
        e_tx = campo(top, 16, "95,00")
        for i, (txt, w) in enumerate((("Tipo", cb_tipo), ("Banco / emissor", e_nome), ("Vencimento", e_venc),
                                      ("Rentabilidade", cb_idx), ("Taxa (%)", e_tx)), start=1):
            rotulo(top, txt).grid(row=i, column=0, sticky="w", padx=14, pady=4)
            w.grid(row=i, column=1, sticky="w", padx=14, pady=4)

        def ok():
            try:
                idx = {"% do CDI": "CDI_PCT", "Prefixado": "PRE", "IPCA +": "IPCA"}[cb_idx.get()]
                tipo = cb_tipo.get()
                nome = f"{tipo} {e_nome.get().strip() or 'Banco'}"
                venc = para_data(e_venc.get()) if e_venc.get().strip() else DATA_DIARIA
                prod = produto(tipo, nome, venc, idx, num(e_tx.get()), isento=tipo in ("LCI", "LCA"))
            except ValueError as e:
                messagebox.showerror("Cadastro", str(e), parent=top)
                return
            self.cart["meus_produtos"] = [m for m in self.cart["meus_produtos"] if m["id"] != prod["id"]] + [prod]
            self.salvar()
            self.recarregar_produtos()
            top.destroy()

        botao(top, "Salvar", COR["verde"], ok).grid(row=6, column=0, columnspan=2, pady=12)

    def janela_premissas(self):
        top = self.dialogo("Premissas da projeção")
        p, bc = self.premissas(), self.mercado.get("premissas_bc", {})
        itens = (("selic", "Selic (% a.a.) - Tesouro Selic"), ("cdi", "CDI (% a.a.)"),
                 ("ipca", "IPCA projetado (% a.a.)"), ("igpm", "IGP-M projetado (% a.a.)"),
                 ("custodia", "Taxa de custódia B3 no Tesouro (% a.a.)"))
        rotulo(top, "Taxas usadas para projetar os pós-fixados até a data final.\n"
                    "Vêm do Banco Central na atualização; você pode mudar.", 9, COR["fraco"],
               justify="left").grid(row=0, column=0, columnspan=2, padx=14, pady=8, sticky="w")
        ents = {}
        for i, (k, txt) in enumerate(itens, start=1):
            rotulo(top, txt).grid(row=i, column=0, sticky="w", padx=14, pady=4)
            ents[k] = campo(top, 10, f"{p[k]:.2f}".replace(".", ","))
            ents[k].grid(row=i, column=1, padx=14)

        def ok():
            try:
                self.cart["premissas"] = {k: num(e.get()) for k, e in ents.items()}
            except ValueError as e:
                messagebox.showerror("Premissas", str(e), parent=top)
                return
            self.salvar()
            self.mostrar_status()
            self.atualizar_bola()
            top.destroy()

        def resetar():
            self.cart["premissas"] = {"custodia": p["custodia"]}
            self.salvar()
            self.mostrar_status()
            self.atualizar_bola()
            top.destroy()

        f = tk.Frame(top, bg=COR["painel"])
        f.grid(row=len(itens) + 1, column=0, columnspan=2, pady=12)
        botao(f, "Salvar", COR["verde"], ok).pack(side="left", padx=4)
        if bc:
            botao(f, "Usar valores do BC", COR["ciano"], resetar).pack(side="left", padx=4)

    # ---------------------------------------------------------- atualizacao
    def atualizar(self, auto=False, so_tesouro=False):
        if getattr(self, "atualizando", False):
            return
        self.atualizando = True
        self.bt_atualizar.configure(state="disabled", text="⏳ Atualizando...")
        self.mostrar_status("⏳ baixando cotações...")

        def trabalho():
            novo, erros = atualizar_mercado(self.mercado, so_tesouro)
            self.root.after(0, lambda: self.fim_atualizacao(novo, erros, auto))

        threading.Thread(target=trabalho, daemon=True).start()

    def auto_atualizar(self):
        """Roda sozinho: dia novo -> baixa tudo; mercado aberto -> atualiza o Tesouro."""
        if self.mercado.get("atualizado_em") != date.today().isoformat():
            self.atualizar(auto=True)
        elif mercado_aberto():
            self.atualizar(auto=True, so_tesouro=True)
        else:
            self.atualizar_bola()  # recalcula o "tenho hoje" mesmo sem cotacao nova
        self.root.after(int(AUTO_MINUTOS * 60 * 1000), self.auto_atualizar)

    def fim_atualizacao(self, novo, erros, auto=False):
        self.atualizando = False
        self.mercado = novo
        gravar_json(F_MERCADO, novo)
        self.bt_atualizar.configure(state="normal", text="🔄 Atualizar dados")
        self.recarregar_produtos()
        self.atualizar_bola()
        if erros and auto:
            self.mostrar_status("⚠ " + " | ".join(e.split(":")[0] for e in erros) +
                                f" sem atualizar (tento de novo em {AUTO_MINUTOS} min)")
        elif erros:
            self.mostrar_status("⚠ " + " | ".join(e.split(":")[0] for e in erros) + " sem atualizar")
            messagebox.showwarning("Atualização", "Algumas fontes não responderam (fico com os dados "
                                                  "salvos anteriormente):\n\n" + "\n".join(erros))


def main():
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
