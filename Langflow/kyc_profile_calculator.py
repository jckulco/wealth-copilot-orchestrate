"""
Componente Custom de Langflow: KYC Profile Calculator

Reemplaza la lógica de onboarding_kyc_flow (Agentic Workflow / Script Nodes,
bloqueado por bugs de plataforma reportados a IBM) con un componente Python
determinístico equivalente, corrigiendo además el bug de edad=0 (causado por
restricciones del sandbox de Script Nodes sobre módulos de fecha).

Reglas de negocio extraídas de:
  - export_get_user_info/get_user_info/tools/onboarding_kyc_flow/onboarding_kyc_flow.json
    (nodos validar_y_calcular y emitir_perfil)

NOTA DE DISEÑO: este componente recibe los 13 campos KYC como UN SOLO input de
texto en formato JSON (en vez de 13 inputs separados). Esto es deliberado: al
exponer el flow como MCP Server, Langflow expone el par Chat Input -> Chat
Output como un tool de un solo parámetro de texto (mismo patrón validado con
el flow "Simple Agent"), en vez de requerir "Tool Mode" por input individual
(que no está disponible para todos los tipos de input en esta versión).

Input esperado (como texto/JSON):
{
  "nombres": "...", "primer_apellido": "...", "segundo_apellido": "...",
  "fecha_nacimiento": "YYYY-MM-DD", "genero": "...", "estado_nacimiento": "...",
  "rfc": "...", "curp": "...", "correo_electronico": "...", "celular": "...",
  "ingresos_mensuales": "...", "horizonte": "...", "objetivo": "..."
}

Output:
  - Message: el bloque ===PERFIL_FINANCIERO=== ... ===FIN_PERFIL=== (o ERROR: ...)
"""

import json
from datetime import date

from lfx.custom import Component
from lfx.io import MessageTextInput, Output
from lfx.schema.message import Message

CAMPOS_REQUERIDOS = [
    "nombres", "primer_apellido", "segundo_apellido", "fecha_nacimiento",
    "genero", "estado_nacimiento", "rfc", "curp", "correo_electronico",
    "celular", "ingresos_mensuales", "horizonte", "objetivo",
]


# --- tabla de acentos para normalizar estado_nacimiento sin depender de unicodedata ---
_ACENTOS = {
    "á": "a", "é": "e", "í": "i", "ó": "o", "ú": "u",
    "Á": "A", "É": "E", "Í": "I", "Ó": "O", "Ú": "U",
    "ñ": "n", "Ñ": "N", "ü": "u", "Ü": "U",
}


def _quitar_acentos(s: str) -> str:
    return "".join(_ACENTOS.get(ch, ch) for ch in s)


# Estados válidos según el backend real (crear_datos_usuario).
# "Ciudad de México" queda deliberadamente fuera: bug de enum documentado
# en el handoff del proyecto. No se hacen mapeos automáticos para ese caso.
ESTADOS_VALIDOS = [
    "Aguascalientes", "Baja California", "Baja California Sur", "Campeche",
    "Coahuila de Zaragoza", "Colima", "Chiapas", "Chihuahua",
    "Durango", "Guanajuato", "Guerrero", "Hidalgo",
    "Jalisco", "México", "Michoacán de Ocampo", "Morelos", "Nayarit",
    "Nuevo León", "Oaxaca", "Puebla", "Querétaro", "Quintana Roo",
    "San Luis Potosí", "Sinaloa", "Sonora", "Tabasco", "Tamaulipas",
    "Tlaxcala", "Veracruz de Ignacio de la Llave", "Yucatán", "Zacatecas",
]
ESTADOS_NORM = {_quitar_acentos(e).lower(): e for e in ESTADOS_VALIDOS}


def _calcular_edad(fecha_nacimiento: date, hoy: date | None = None) -> int:
    """Cálculo real de edad a partir de fecha_nacimiento (YYYY-MM-DD).

    En el flow original esto quedaba hardcodeado en 0 porque el sandbox de
    Script Nodes bloqueaba el código al detectar módulos de fecha/tiempo.
    Aquí no hay esa restricción, así que se calcula de forma directa.
    """
    if hoy is None:
        hoy = date.today()
    edad = hoy.year - fecha_nacimiento.year
    # Ajusta si el cumpleaños de este año aún no ha ocurrido
    if (hoy.month, hoy.day) < (fecha_nacimiento.month, fecha_nacimiento.day):
        edad -= 1
    return edad


class KYCProfileCalculator(Component):
    display_name = "KYC Profile Calculator"
    description = (
        "Recibe los 13 campos KYC de Meridian como texto JSON, valida, normaliza "
        "y calcula (edad, perfil_riesgo, nivel_ingreso), y devuelve el bloque "
        "PERFIL_FINANCIERO. Reemplazo determinístico de onboarding_kyc_flow "
        "(Script Nodes, bloqueado por bug de plataforma)."
    )
    icon = "calculator"
    name = "KYCProfileCalculator"

    inputs = [
        MessageTextInput(
            name="datos_kyc_json",
            display_name="Datos KYC (JSON)",
            info=(
                "JSON con los 13 campos: nombres, primer_apellido, segundo_apellido, "
                "fecha_nacimiento (YYYY-MM-DD), genero, estado_nacimiento, rfc, curp, "
                "correo_electronico, celular, ingresos_mensuales, horizonte, objetivo."
            ),
            required=True,
        ),
    ]

    outputs = [
        Output(display_name="Perfil Financiero (bloque)", name="perfil_financiero_block", method="build_block"),
    ]

    # --- parseo del input ---
    def _parsear_input(self) -> tuple[dict, str]:
        """Devuelve (datos, error). Si error no está vacío, datos puede venir incompleto."""
        texto = self.datos_kyc_json.strip()
        try:
            datos = json.loads(texto)
        except json.JSONDecodeError as e:
            return {}, f"JSON invalido: {e}"

        if not isinstance(datos, dict):
            return {}, "El JSON debe ser un objeto con los 13 campos KYC."

        faltantes = [c for c in CAMPOS_REQUERIDOS if c not in datos or datos.get(c) in (None, "")]
        if faltantes:
            return datos, "Faltan campos requeridos: " + ", ".join(faltantes)

        return datos, ""

    # --- lógica central, equivalente a validar_y_calcular + emitir_perfil ---
    def _procesar(self) -> dict:
        datos, error_parseo = self._parsear_input()
        if error_parseo:
            return {"error": error_parseo, "es_valido": False, "perfil_financiero_block": ""}

        error = ""

        # --- genero ---
        genero_norm = str(datos["genero"]).strip().lower()
        if genero_norm not in ("masculino", "femenino"):
            error = "genero invalido: debe ser 'masculino' o 'femenino'"

        # --- estado_nacimiento ---
        estado_input_norm = str(datos["estado_nacimiento"]).strip()
        estado_key = _quitar_acentos(estado_input_norm).lower()
        estado_norm = ESTADOS_NORM.get(estado_key, estado_input_norm)
        if not error and estado_key not in ESTADOS_NORM:
            error = "estado_nacimiento no soportado por el sistema actualmente: " + estado_input_norm

        # --- ingresos_mensuales ---
        ingresos_num = 0.0
        if not error:
            ingresos_limpio = (
                str(datos["ingresos_mensuales"])
                .replace(",", "")
                .replace("$", "")
                .strip()
            )
            ingresos_limpio = ingresos_limpio.replace(" pesos", "").replace("pesos", "")
            try:
                ingresos_num = float(ingresos_limpio)
            except ValueError:
                error = "ingresos_mensuales no es un numero valido: " + str(datos["ingresos_mensuales"])
            if not error and ingresos_num <= 0:
                error = "ingresos_mensuales debe ser > 0"

        # --- fecha_nacimiento + edad real (fix del bug original) ---
        fecha_norm = str(datos["fecha_nacimiento"]).strip()
        edad_calculada = 0
        if not error:
            partes = fecha_norm.split("-")
            if len(partes) != 3:
                error = "fecha_nacimiento invalida, formato esperado YYYY-MM-DD"
            else:
                try:
                    anio_nac, mes_nac, dia_nac = int(partes[0]), int(partes[1]), int(partes[2])
                    fecha_obj = date(anio_nac, mes_nac, dia_nac)
                    edad_calculada = _calcular_edad(fecha_obj)
                except ValueError:
                    error = "fecha_nacimiento invalida, formato esperado YYYY-MM-DD"

        # --- horizonte / objetivo ---
        horizonte_norm = str(datos["horizonte"]).strip().lower()
        objetivo_norm = str(datos["objetivo"]).strip().lower()
        if not error and horizonte_norm not in ("corto", "mediano", "largo"):
            error = "horizonte invalido: " + str(datos["horizonte"])
        if not error and objetivo_norm not in ("liquidez", "crecimiento", "retiro"):
            error = "objetivo invalido: " + str(datos["objetivo"])

        # --- celular (solo digitos) ---
        celular_norm = "".join(ch for ch in str(datos["celular"]) if ch.isdigit())

        # --- perfil_riesgo (primer match gana) ---
        perfil_riesgo_calc = ""
        if not error:
            if objetivo_norm == "liquidez" or horizonte_norm == "corto":
                perfil_riesgo_calc = "Conservador"
            elif objetivo_norm == "retiro" and edad_calculada > 55:
                perfil_riesgo_calc = "Conservador"
            elif objetivo_norm == "retiro" and 45 <= edad_calculada <= 55:
                perfil_riesgo_calc = "Moderado"
            elif objetivo_norm == "retiro" and edad_calculada < 45:
                perfil_riesgo_calc = "Agresivo"
            elif objetivo_norm == "crecimiento" and horizonte_norm == "largo":
                perfil_riesgo_calc = "Agresivo"
            else:
                perfil_riesgo_calc = "Moderado"

            # guardarrail
            if edad_calculada > 60 and perfil_riesgo_calc == "Agresivo":
                perfil_riesgo_calc = "Moderado"

        # --- nivel_ingreso ---
        nivel_ingreso_calc = ""
        if not error:
            if ingresos_num < 30000:
                nivel_ingreso_calc = "Bajo"
            elif ingresos_num <= 100000:
                nivel_ingreso_calc = "Medio"
            else:
                nivel_ingreso_calc = "Alto"

        es_valido = error == ""

        nombre_completo = (
            f"{str(datos['nombres']).strip()} "
            f"{str(datos['primer_apellido']).strip()} "
            f"{str(datos['segundo_apellido']).strip()}"
        )

        if es_valido:
            bloque = (
                "===PERFIL_FINANCIERO===\n"
                f"nombre: {nombre_completo}\n"
                f"edad: {edad_calculada}\n"
                f"ingresos_mensuales_mxn: {ingresos_num}\n"
                f"horizonte: {horizonte_norm}\n"
                f"objetivo: {objetivo_norm}\n"
                "moneda_preferida: MXN\n"
                f"perfil_riesgo: {perfil_riesgo_calc}\n"
                f"nivel_ingreso: {nivel_ingreso_calc}\n"
                "===FIN_PERFIL==="
            )
        else:
            bloque = ""

        return {
            "error": error,
            "es_valido": es_valido,
            "perfil_financiero_block": bloque,
        }

    def build_block(self) -> Message:
        resultado = self._procesar()
        texto = resultado["perfil_financiero_block"] if resultado["es_valido"] else f"ERROR: {resultado['error']}"
        return Message(text=texto)
