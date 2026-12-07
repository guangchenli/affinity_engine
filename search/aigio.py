"""Binary combinational AIGER I/O and a structurally hashed gate builder."""

class Builder:
    def __init__(self, n):
        self.n = n
        self.gates = []
        self.canon = {}

    def land(self, x, y):
        if x == 0 or y == 0 or x == y ^ 1:
            return 0
        if x == 1 or x == y:
            return y
        if y == 1:
            return x
        key = tuple(sorted((x, y), reverse=True))
        if key not in self.canon:
            self.gates.append(key)
            self.canon[key] = 2 * (self.n + len(self.gates))
        return self.canon[key]

    def lor(self, x, y):
        return self.land(x ^ 1, y ^ 1) ^ 1

    def lxor(self, x, y):
        return self.lor(self.land(x, y ^ 1), self.land(x ^ 1, y))

    def full_adder(self, a, b, carry):
        tmp = self.lxor(a,b)
        return (self.lxor(tmp,carry),
                self.lor(self.land(a,b),self.land(tmp,carry)))

    def ripple(self, rows):
        carry = 0
        out = []
        for a,b in rows:
            bit, carry = self.full_adder(a,b,carry)
            out.append(bit)
        return out

    def encode(self, outputs):
        def delta(value):
            while value >= 128:
                data.append((value & 127) | 128)
                value >>= 7
            data.append(value)
        data = bytearray(f"aig {self.n+len(self.gates)} {self.n} 0 {len(outputs)} {len(self.gates)}\n".encode())
        data.extend("".join(f"{l}\n" for l in outputs).encode())
        for k,(x,y) in enumerate(self.gates, self.n+1):
            delta(2*k-x)
            delta(x-y)
        return bytes(data)

def read(path):
    with path.open('rb') as f:
        header=f.readline().split()
        if len(header)<6 or any(int(v) for v in header[6:]):
            raise ValueError("AIGER extended properties are unsupported")
        magic,m,n,l,o,a=header[:6]
        m,n,l,o,a=map(int,(m,n,l,o,a))
        if magic!=b'aig' or l!=0 or m!=n+a:
            raise ValueError("expected ordinary combinational binary AIGER")
        outputs=[int(f.readline()) for _ in range(o)]
        def delta():
            v=0;shift=0
            while True:
                b=f.read(1)[0];v|=(b&127)<<shift
                if b<128:return v
                shift+=7
        gates=[]
        for i in range(n+1,n+1+a):
            x=2*i-delta()
            y=x-delta()
            if not 0<=y<=x<2*i:
                raise ValueError("malformed AND fanins")
            gates.append((x,y))
        if any(not 0<=out<2*(m+1) for out in outputs):
            raise ValueError("malformed output literal")
    return n,gates,outputs

def encode_live(n,gates,outputs,keep_prefix=0):
    live=set(range(n+1,n+1+keep_prefix));todo=list(outputs)
    while todo:
        v=todo.pop()//2
        if v<=n or v in live:continue
        live.add(v);todo.extend(gates[v-n-1])
    align=sorted(live)
    remap={v:v for v in range(n+1)}
    remap.update({v:n+1+j for j,v in enumerate(align)})
    def lit(l):return remap[l//2]*2+(l&1)
    b=Builder(n)
    b.gates=[tuple(sorted(map(lit,gates[v-n-1]),reverse=True)) for v in align]
    return b.encode(list(map(lit,outputs))),align
