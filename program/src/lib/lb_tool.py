######## MODELS ############################

from pydantic import BaseModel, field_validator
import lb_config
import json
import string
import random
from datetime import datetime, timedelta
import lb_config
import hashlib
from typing import Union
import lib.lb_log as lb_log

class login_res(BaseModel):
    token: str

class message_req(BaseModel):
	text: str
	seconds: int
	token: str 

class targa_req(BaseModel):
	targa: str
	nomeveicolo: str
	tara: int
	token: str
	
class user(BaseModel):
	username: str
	password: str
	descrizione: str
	seclev: int
	
class setup_opcua(BaseModel):
	ip: str
	port: int
	node_realtime: str
	node_lastweight: str
	node_datetime: str
	node_tare: str

class setup_nameserial(BaseModel):
	token: str
	name_serial: Union[str, None] = ""

class setup_connection(BaseModel):
	token: str
	connection_type: str = "serial"
	ip: Union[str, None] = ""
	port: Union[int, None] = 0
	timeout: Union[float, None] = 1

class use_rename(BaseModel):
    use: Union[bool, None] = None
    rename: Union[str, None] = None

    @field_validator('rename', mode='before')
    def empty_string_to_none(cls, v):
        if isinstance(v, str) and v.strip() == "":
            return None
        return v

class list_settings(BaseModel):
	prog_one: Union[bool, None] = None
	prog_two: Union[bool, None] = None
	pid_one: Union[bool, None] = None
	pid_two: Union[bool, None] = None
	bil: Union[bool, None] = None
	customer: Union[use_rename, None] = None
	supplier: Union[use_rename, None] = None
	material: Union[use_rename, None] = None
	plate: Union[use_rename, None] = None
	net_weight: Union[bool, None] = None
	date_time_one: Union[bool, None] = None
	weight_one: Union[bool, None] = None
	date_time_two: Union[bool, None] = None
	weight_two: Union[bool, None] = None

class buttons_settings(BaseModel):
	tare: Union[bool, None] = None
	p_tare: Union[bool, None] = None
	zero: Union[bool, None] = None
	print: Union[bool, None] = None
	weight_one: Union[bool, None] = None
	weight_two: Union[bool, None] = None

######## UTILITY ############################

import os
from datetime import datetime, timedelta

def Load(fileName):
	list = []
	fp = lb_config.db_path + fileName
	if os.path.exists(fp):
		try:
			with open(fp, "r") as file:
				list = json.loads(file.read())
		except:
			lb_log.error("(Load)Impossibile importare: %s"% fp)
	else:
		lb_log.error("(Load)File non trovato: %s"% fp)
	return list

def Save(fileName, list):
	fp = lb_config.db_path + fileName
	if os.path.exists(fp):
		try:
			with open(fp, "w") as file:
				my_json = json.dumps(list, indent=4)
				file.write(my_json)
				return True
		except:
			lb_log.error("(Dumps)Impossibile sovrascrivere il file: %s"% fp)
	else:
		lb_log.error("(Dumps)File non trovato: %s"% fp)
	return False

def SearchDictOfList(slist, skey, svalue):
	idx = 0
	for p in slist:
		if p[skey] == svalue:
			return p, idx
		idx = idx + 1
	return None, -1

def is_not_expired(datetime_expire):
    datetime_object_expire = datetime.strptime(datetime_expire, '%d/%m/%Y %H:%M:%S')
    if datetime_object_expire > datetime.now():
        return True
    else:
        return False

def IsAuthorizated(token):
	authorizated = False
	tokenx, idx = SearchDictOfList(lb_config.db_tokens, "token", token)
	if tokenx != None:
		if is_not_expired(tokenx["dateExpire"]):
			userz, idz = SearchDictOfList(lb_config.db_users, "username", tokenx["username"])
			if userz != None:
				if userz["seclev"] == 5:
					authorizated = True
	return authorizated

def FromIdUser():
	idUser = 0
	if lb_config.db_users[0]["username"] == lb_config.superuser:
		idUser = 1
	return idUser

def HashPassword(password):
	plaintext = password.encode()
	d = hashlib.sha3_256(plaintext)
	hash = d.hexdigest()
	return hash

def CreateToken(username):
	characters = username + string.ascii_letters + string.digits + string.ascii_letters
	token = ''.join(random.choice(characters) for i in range(54))
	dateCreate = datetime.now().strftime("%d/%m/%Y %H:%M:%S")
	dateExpire = (datetime.now() + timedelta(days=2)).strftime("%d/%m/%Y %H:%M:%S") 
	myDict = {"username": username, "token": token, "dateCreate": dateCreate, "dateExpire": dateExpire}
	lb_config.db_tokens.append(myDict)
	if Save(lb_config.path_tokens, lb_config.db_tokens):
		return token
	return ""
	
def TokenTrue(token):
	tokenx, idx = SearchDictOfList(lb_config.db_tokens, "token", token)
	if tokenx != None:
		if is_not_expired(tokenx["dateExpire"]):
			return True	
	return False
	
def Checksum(stringa):
	totale = 0
	for i in stringa:
		totale = totale + ord(i)
	totale_esa = hex(totale)
	return totale_esa[-2:]
	
def CreatePascode(number: int):
	stringa = ""
	for n in str(number):
		stringa = stringa + chr(65+int(n))
	return stringa
