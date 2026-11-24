Retire os dados dos cálculos de drenagem, pavimentação e terraplenagem de um processo e grave `calculos_entrada.json`, seguindo o CLAUDE.md ("Conferência dos cálculos de drenagem, pavimentação e terraplenagem e conferência técnica de projeto").

Argumento: $ARGUMENTS  (número do processo)

Você NÃO refaz as contas e NÃO julga o projeto: só copia os dados com cuidado. Depois que você terminar, o robô roda `sei_calculos.py`, que refaz tudo pelas normas de Goiânia (Lei 9.511/2014, Diretrizes de Microdrenagem 2010, Portaria SEINFRA 043/2021, Diretrizes de Pavimentação 2010 com o método do DNER 667) e pela bibliografia técnica de `normas/tecnica/` (bueiros, dissipadores, canais, lençol freático: só como aviso ao analista), e põe o que não confere nas pendências.

1. Use a coleta mais recente do processo em caixa/. Em `para_analise.txt`, ache os documentos com cálculo: memorial descritivo, memória de cálculo, planilhas de dimensionamento, pranchas do projeto (tabelas de PV, perfis, quadros de vazão), estudo hidrológico, detalhe de lançamento; de pavimentação, o memorial de dimensionamento (classe da via, N, ensaios de CBR, camadas e materiais) e a seção tipo; de terraplenagem, as notas de serviço (estaca, cota do terreno, cota do greide, áreas de corte e aterro), o perfil longitudinal (curvas verticais) e o quadro de volumes por rua. Os dados podem estar em qualquer documento do processo, com PDF como fonte, salvo a exceção da prévia DWG na avulsa descrita abaixo.
2. Leia o texto desses documentos em `documentos/NNN_*.txt` e copie os números das tabelas e das figuras.
   - Na conferência de cálculos solicitada por si ou como parte da minuciosa, abra TODAS as pranchas e quadros do projeto, sem limite, e registre a conferência conforme `.claude/regras/pranchas.md`. Grave `"abrangencia_pranchas": "integral"` na raiz de `calculos_entrada.json`, mesmo se alguma folha estiver indisponível ou se o processo não tiver pranchas (nesse caso, grave `"pranchas": []`).
   - Na coleta limitada da análise completa, abra só as pranchas e os quadros que contêm dados de cálculo necessários para preencher o JSON (tabelas, perfis, seções e detalhes citados no passo 1). Grave `"abrangencia_pranchas": "limitada"` na raiz. Registre somente as folhas abertas no campo "pranchas" de `calculos_entrada.json`, com documento e número SEI, folha, título, o dado lido e o resultado da leitura. Registre dados faltantes em "nao_encontrado" e indique na análise que a conferência de todas as pranchas ainda precisa ser feita.
   - Na conferência avulsa, as saídas autorizadas são `pranchas_conferidas.md` (registro imediato de cada prancha, conforme a regra) e `calculos_entrada.json`. Grave a cobertura em "pranchas" de `calculos_entrada.json`, com uma entrada por folha. Para cada folha indisponível, use "resultado": "não verificada" e informe a causa em "observacao". Informe no resumo final quantas folhas havia e quantas foram conferidas.
   - Na conferência avulsa, para uma folha que só existe em DWG, use a imagem `NNN_dwg_pN.png` se ela já estiver na pasta, para registrar a cobertura e ler valores quando for a única fonte, citando a prévia como fonte. Sem a prévia, registre a folha como "não verificada" com a observação "indisponível: folha só em DWG, não lido nesta conferência".
   - Na conferência avulsa, registre os alertas em `calculos_entrada.json`, no campo "alertas" da raiz.
   - Se dois documentos trazem valores diferentes para o mesmo dado, use o mais recente e registre a divergência em "nao_encontrado".
3. Grave `<processo>/calculos_entrada.json` na pasta da coleta, no formato abaixo. Regras:
   - Copie os números como estão (pode ser "1,25", "400 mm", "2%"; o robô entende vírgula e unidade). Não arredonde, não converta, não calcule nada.
   - Cada trecho/item leva "fonte": documento e lugar ("Memorial descritivo (SEI 11638599), quadro 2"; "Prancha 03/05 (SEI 11638601), tabela de PV").
   - O que o processo não traz fica FORA do JSON (não ponha zero nem estimativa) e vai em "nao_encontrado" com uma frase ("cotas de terreno dos PVs", "capacidade das bocas de lobo").
   - Só inclua as seções que o processo tem. Um processo só de ligação predial de águas pluviais tem apenas "lancamentos" entre as seções de cálculo. Marque "ligacao_predial": true e mantenha "processo", a cobertura de folhas em "pranchas" e os demais campos comuns aplicáveis.
   - Reservatório com mais de uma descarga de fundo igual (ex.: "2 tubos DN 1000"): grave o diâmetro de UMA em `"d_orificio"` e a quantidade em `"n_orificios"`; `"qs_proj"` é a vazão total de saída declarada.
   - Classe do tubo: se o memorial, a planilha, a legenda ou a nota da prancha disserem a classe de resistência do tubo de concreto (PA-1, PA-2, PA-3, PA-4, PS-1, PS-2), grave em `"classe_tubo"` do trecho como está escrito; se a classe for uma só para a rede toda, grave em `"parametros": {"classe_tubo": "PA-1"}`. Sem indicação no projeto, deixe "" (o robô confere pela tabela da SEINFRA e pela NBR 8890 e avisa que o projeto não informa).
   - Localização do trecho de rede: confira na planta. Se estiver fora do leito da via (por exemplo, em APP, área verde ou lote), grave `"fora_da_via": true` e indique o local em `"descricao"`. Se a planta confirmar que o trecho está sob o pavimento, inclusive na ponta do lançamento, grave `"fora_da_via": false`. Se a posição for desconhecida, omita a chave. O recobrimento mínimo de 1,00 m vale sob o pavimento. Identifique o destino de lançamento em "pv_jus" quando comprovado pelos documentos. Para a ponta rasa no lançamento identificado, o resultado é VERIFICAR quando estiver confirmada sob o pavimento e ALERTA nos outros dois casos. Nos demais trechos com posição desconhecida, aplica-se a regra geral de recobrimento e a carga do tubo é estimada com tráfego rodoviário. A área de contribuição só afeta a análise hidráulica.
   - Pavimento: se o projeto declarar a largura da base ou sub-base (maior que a do revestimento, porque passa sob a sarjeta e o meio-fio), grave `"largura_base_m"`.
   - "parametros" são os que o PROJETO declarou (T, C, tc inicial, equação, constantes da IDF), não os da norma.
   - "c" e "area_ha" de cada trecho: a área de contribuição PRÓPRIA do trecho (não a acumulada). Se o projeto só traz a área acumulada, ponha-a em "area_acum_ha" e explique em "nao_encontrado".
   - "pavimento": uma linha por via ou seção tipo dimensionada. "classe" exatamente como um destes: "expressa", "arterial pesado", "arterial" (meio pesado), "coletora", "local com passagem", "local sem passagem"; se o projeto usa outro nome, ponha o nome dele em "classe_projeto" e deixe "classe" de fora. "classe_comprovada": true só se o processo traz o documento da Secretaria de Planejamento que classifica a via. Cada camada com "camada" (revestimento, base, sub-base, reforço), "material" como está no projeto (CBUQ, TSD, BGS, cascalho, solo-cimento…) e "espessura_cm"; solo-cimento leva "resistencia_kgf_cm2" se constar; "K" só se o projeto o declarar. Se o processo trouxer a extensão e a largura pavimentada da rua, grave "extensao_m" e "largura_m" e as quantidades declaradas por rua ("volume_sub_base_m3", "volume_base_m3", "volume_reforco_m3", "area_revestimento_m2") da planilha de quantitativos ou do memorial.
   - CBR do pavimento: grave em "cbr_subleito" o CBR do subleito original, antes de qualquer substituição, conforme as sondagens e os ensaios representativos da via. A exigência de substituir pelo menos 1,00 m (DNER 667, CBR < 2%) é verificada com esse valor. Se o original não estiver identificado, omita "cbr_subleito" e registre a falta em "nao_encontrado", com a via. Em caso de substituição, extraia "cbr_substituicao" dos ensaios ou da especificação do material de troca e grave "espessura_substituicao_cm". Grave em "cbr_dimensionamento" o CBR adotado no cálculo da espessura quando o projeto o identificar, inclusive se coincidir com o do material de troca. Em caso de substituição, se o memorial ou a planilha não indicarem o CBR adotado, omita "cbr_dimensionamento" e registre a falta em "nao_encontrado".
   - "terraplenagem": uma entrada em "vias" por rua, com as estacas da nota de serviço ("dist_m" é a distância acumulada desde o início da rua). "espessura_pavimento_cm" é a espessura total do pavimento da rua (para achar a cota do subleito). "justificativa": o texto do projeto que justifica corte ou aterro acima de 50 cm ou mostra as cotas de soleira. Volumes de corte e aterro declarados por rua e, se houver, o total de todas as ruas. "rampas_pct": as porcentagens de rampa escritas no perfil longitudinal, na ordem, com sinal (só as que o projeto informa). "cruzamentos": os cruzamentos da nota de serviço ou do perfil (estaca e nome da via) e "captacao": true quando o projeto de drenagem (ou a planta) mostra boca de lobo ou outra captação nesse cruzamento, false quando mostra que não há; sem como saber, deixe a chave de fora. Nota de serviço longa: pegue todas as estacas que estiverem no texto ou na planilha; se só houver imagem, as que der para ler, e diga em "nao_encontrado" o que faltou.
   - Bueiros ("bueiros", OAC: bueiros tubulares e celulares sob via ou aterro): uma entrada por bueiro, com "tipo" ("tubular" ou "celular"), "dn" (tubular) ou "base_m" e "altura_m" (celular, por célula), "linhas" (número de tubos ou células lado a lado), "q_m3s" (vazão de projeto do bueiro, a do HUT), "hw_montante_m" (nível de água a montante medido do FUNDO do bueiro, se o projeto o mostrar) e "dissipador_saida" (o dispositivo na saída, como está no projeto; "" se não houver).
   - Dissipadores de energia ("dissipadores": na saída de galeria, bueiro, canal ou escada): "tipo" como está no projeto (ex.: "bacia de impacto tipo VI", "tapete de enrocamento", "bacia tipo IV", "escada hidráulica", "gabião"), "q_m3s", "v_ms" (velocidade na entrada do dissipador), "lamina_m" (altura da água na entrada) e "dn" (diâmetro da tubulação que chega), o que o projeto trouxer.
   - Canais abertos ("canais": canal de drenagem, vertedouro, valeta grande, canalização de córrego): "revestimento" como está no projeto (concreto, gabião, colchão Reno 0,17 m, grama, terra...), "q_m3s", "base_m", "altura_m" (altura útil da seção), "talude_z" (horizontal por 1 vertical; 0 se retangular), "n" (Manning do projeto), "declividade" (em %), "borda_livre_m" e "v_proj" se declarados.
   - Lençol freático: se as sondagens ou o memorial de pavimentação mostrarem o nível de água, grave na linha da via em "pavimento" o campo "na_abaixo_subleito_m" (profundidade do nível de água abaixo do subleito, em m, na época das chuvas se o documento disser) e "drenagem_profunda": true se o projeto prevê dreno profundo, camada drenante ou rebaixamento; false se não prevê.
   - Lançamento ("lancamentos") só para LIGAÇÃO PREDIAL: águas pluviais de um lote ou edificação ligadas à rede do Município (sarjeta, boca de lobo, PV, caixa de passagem ou galeria). Nesse caso grave também "ligacao_predial": true e use a tipologia do Apêndice 9 (normas/internas/apendice_9_tipologias_lancamento.txt): "sarjeta", "boca_de_lobo", "galeria_com_bl", "pv_caixa" ou "galeria_existente". Em loteamento, condomínio, rede de galerias, reservatório ou obra viária, não grave "lancamentos" nem "ligacao_predial": o Apêndice 9 não se aplica. Ele é regra interna: aqui só classifica a ligação para avisar o analista.
4. Não mexa no `analise.json` e não escreva pendências: o robô junta a conferência à análise.

Formato (todas as chaves são opcionais, menos "processo"):
```json
{
  "processo": "26.18.000001234-5",
  "pranchas": [{"documento": "nome e número SEI", "folha": "16/25", "titulo": "título do carimbo",
                "conferido": "o que foi conferido", "resultado": "confere | atenção | não confere | não verificada",
                "observacao": "achado ou causa da indisponibilidade"}],
  "fontes": ["Memorial descritivo (SEI 11638599)", "Prancha 03/05 (SEI 11638601)"],
  "nao_encontrado": ["cotas de terreno dos PVs 7 a 9"],
  "ligacao_predial": false,
  "parametros": {"T": 5, "C": 0.5, "tc_inicial": 10, "macrozona_construida": false, "equacao": 1,
                 "idf": {"b": 0.974711, "c": 24.8, "B1": 56.7928, "B2": 64.3044}},
  "rede": [{"pv_mont": "PV1", "pv_jus": "PV2", "extensao": 48.5, "cota_terreno_mont": 801.2, "cota_terreno_jus": 800.4,
            "cota_fundo_mont": 799.6, "cota_fundo_jus": 799.0, "material": "concreto | PVC | PEAD | celular",
            "dn": 400, "linhas": 1, "area_ha": 0.82, "c": 0.5, "n": 0.013, "declividade": "1,24%",
            "descricao": "", "classe_tubo": "",
            "q_proj_ls": 210.4, "v_proj": 2.1, "hd_proj": 0.71, "tc_proj": 10.4, "fonte": "..."}],
  "sarjetas": [{"pv_mont": "PV1", "pv_jus": "PV2", "lado": "D", "via": "RUA | AVENIDA", "area_ha": 0.35,
                "declividade_pct": 2.0, "tc": 10, "lamina": 0.13, "decl_transv_pct": 3, "n_bl": 2, "cap_bl_ls": 60,
                "q_proj_ls": 48.0, "fonte": "..."}],
  "reservatorio": {"area_ha": 3.2, "c_pos": 0.7, "tc_min": 12, "kc": 1.15, "perimetro_m": 780, "T": 20,
                   "cd_orificio": 0.61, "d_orificio": 0.3, "n_orificios": 1, "profundidade_util": 1.8, "qs_proj": 0.15,
                   "volume_proj": 950, "largura_fundo": 12, "talude_z": 1.5, "comprimento_proj": 40,
                   "vertedouro_largura": 2.0, "vertedouro_carga": 0.3, "vertedouro_cd": 1.71,
                   "q_vertedouro_proj": 0.56, "fonte": "..."},
  "hut": {"area_km2": 2.5, "talvegue_km": 2.1, "desnivel_m": 35, "CN": 86, "metodo": "HUT | SCS curvilíneo | Racional",
          "estrutura": "bueiro | ponte", "macrozona_construida": false, "T": 10, "tc_min": 38, "duracao_min": 120,
          "q_proj": 32.5, "fonte": "..."},
  "lancamentos": [{"tipologia": "boca_de_lobo", "dn_mm": 300, "q_ls": 85, "v_ms": 2.4, "declividade": 0.01,
                   "extensao": 12, "cota_tampa": 801.0, "cota_fundo": 799.9, "descricao": "Qd. 12 Lt. 4, Rua X",
                   "fonte": "..."}],
  "bueiros": [{"id": "BSTC Rua 5 (est. 12)", "tipo": "tubular", "dn": 1000, "linhas": 2, "q_m3s": 3.8,
               "hw_montante_m": 1.9, "dissipador_saida": "bacia de impacto tipo VI", "fonte": "..."}],
  "dissipadores": [{"id": "Lançamento L1", "tipo": "bacia de impacto tipo VI", "q_m3s": 1.2, "v_ms": 4.1,
                    "lamina_m": 0.35, "dn": 800, "fonte": "..."}],
  "canais": [{"id": "Canal da APP", "revestimento": "gabião", "q_m3s": 6.5, "base_m": 2.0, "altura_m": 1.5,
              "talude_z": 0, "n": 0.025, "declividade": "0,8%", "borda_livre_m": 0.3, "fonte": "..."}],
  "pavimento": [{"via": "Rua 1", "classe": "local com passagem", "classe_comprovada": false, "N": "1,0 x 10^5",
                 "cbr_subleito": 6, "cbr_substituicao": 10, "cbr_dimensionamento": 10, "espessura_substituicao_cm": 30, "cbr_reforco": 12,
                 "cbr_sub_base": 30, "cbr_base": 60, "H_declarado_cm": 38, "inclinacao_transversal_pct": 3,
                 "camadas": [{"camada": "revestimento", "material": "TSD", "espessura_cm": 2.5},
                             {"camada": "base", "material": "BGS", "espessura_cm": 15},
                             {"camada": "sub-base", "material": "cascalho", "espessura_cm": 20}],
                 "extensao_m": 320, "largura_m": 7, "volume_sub_base_m3": 448, "volume_base_m3": 336,
                 "area_revestimento_m2": 2240, "largura_base_m": 7.6, "na_abaixo_subleito_m": 2.4,
                 "drenagem_profunda": false, "fonte": "..."}],
  "terraplenagem": {"vias": [{"via": "Rua 1", "espessura_pavimento_cm": 37.5, "justificativa": "",
                              "estacas": [{"estaca": "0", "dist_m": 0, "cota_terreno": 801.25, "cota_greide": 801.40,
                                           "area_corte_m2": 0, "area_aterro_m2": 1.8}],
                              "curvas_verticais": [{"pi": "PIV 2", "L_m": 40, "i1_pct": 2.1, "i2_pct": -1.5}],
                              "rampas_pct": [2.1, -1.5], "cruzamentos": [{"estaca": "12", "via": "Rua 5", "captacao": true}],
                              "volume_corte_m3": 120.4, "volume_aterro_m3": 310.2, "fonte": "..."}],
                    "total_corte_m3": 120.4, "total_aterro_m3": 310.2}
}
```
Unidades: extensões, larguras e cotas em m; espessuras de pavimento em cm; CBR e declividades em %; áreas de seção em m²; DN em mm; áreas em ha (no HUT, km²); vazões da rede, sarjeta e lançamento em L/s; do reservatório, do HUT, dos bueiros, dissipadores e canais em m³/s; tempos em min; volumes em m³. A `lamina` da sarjeta é em metros (0,13 = 13 cm). Se o campo trouxer a unidade escrita ("0,25%", "400 mm", "0,4 m"), ela vale mais que o limiar de conversão.

No fim, uma linha: quantos trechos, sarjetas, lançamentos, bueiros, dissipadores e canais foram extraídos, se há reservatório e HUT, quantas vias de pavimento e de terraplenagem (e estacas), e quantos itens ficaram em "nao_encontrado". Não rode a conferência nem outros comandos.
