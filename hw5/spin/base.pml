mtype = {s0, s1, s2, s3};
mtype state = s0;

#define idle  (state == s0)
#define req   (state == s1)
#define ack   (state == s2)
#define error (state == s3)

active proctype Model() {
    do
    :: d_step { state == s0; state = s1; }
    :: d_step { state == s1; state = s1; }
    :: d_step { state == s1; state = s2; }
    :: d_step { state == s2; state = s0; }
    :: d_step { state == s3; state = s3; }
    od
}

ltl p1 { [] !error }
ltl p2 { [] (idle -> X req) }
ltl p3 { [] (ack -> X idle) }
ltl p4 { [] (req -> <> ack) }
